import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.user import User
from app.repositories.snapshot_repo import SnapshotRepository
from app.schemas.snapshot import (
    HistoryObservation,
    PriceHistoryResponse,
    PriceSummary,
    SnapshotCreate,
    SnapshotResponse,
)
from app.services.observation_service import ObservationService


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SnapshotService:
    @staticmethod
    def public_product_url(value: Optional[str]) -> Optional[str]:
        """Catalogue links never retain query/fragment credentials or tracking."""
        import ipaddress
        from urllib.parse import urlsplit, urlunsplit

        if not value or len(value) > 2000:
            return None
        try:
            url = urlsplit(value)
            host = (url.hostname or "").lower()
            if (
                url.scheme != "https"
                or not host
                or url.username
                or url.password
                or url.port not in (None, 443)
                or host in {"localhost"}
                or host.endswith((".local", ".internal", ".lan", ".home"))
            ):
                return None
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                address = None
            # Stored catalogue URLs are later navigated to by clients; a
            # private/metadata address must never be stored as a product link.
            if address is not None and not address.is_global:
                return None
            return urlunsplit((url.scheme, url.netloc, url.path, "", ""))
        except ValueError:
            return None

    def __init__(
        self,
        snapshot_repo: Optional[SnapshotRepository] = None,
        observation_service: Optional[ObservationService] = None,
    ):
        self.snapshot_repo = snapshot_repo or SnapshotRepository()
        self.observation_service = observation_service or ObservationService(
            snapshot_repo=self.snapshot_repo
        )

    def normalize_product_identity(self, retailer: str, retailer_product_id: str) -> tuple[str, str]:
        """Normalises retailer and product id. Listings are keyed by retailer + retailer_product_id."""
        norm_retailer = retailer.strip().lower()
        norm_product_id = retailer_product_id.strip()
        if "amazon" in norm_retailer:
            norm_product_id = norm_product_id.upper()
        return norm_retailer, norm_product_id

    def process_snapshot(
        self,
        db: Session,
        user: User,
        data: SnapshotCreate,
    ) -> SnapshotResponse:
        norm_retailer, norm_product_id = self.normalize_product_identity(
            data.retailer,
            data.retailer_product_id,
        )
        public_url = self.public_product_url(data.url)

        # 1. Upsert listing
        listing = self.snapshot_repo.get_listing_by_identity(
            db,
            retailer=norm_retailer,
            retailer_product_id=norm_product_id,
        )
        if listing:
            self.snapshot_repo.update_listing(
                db,
                listing=listing,
                title=data.title,
                url=public_url,
            )
        else:
            listing = self.snapshot_repo.create_listing(
                db,
                retailer=norm_retailer,
                retailer_product_id=norm_product_id,
                title=data.title,
                url=public_url,
            )

        # 2. Store product snapshot (belongs to user and listing)
        snapshot = self.snapshot_repo.create_snapshot(
            db,
            user_id=user.id,
            listing_id=listing.id,
            captured_price=data.price,
            availability=data.availability,
            document_id=data.document_id,
            missing_fields=data.missing_fields,
        )

        # 3. Shared observation recording & alert evaluation
        in_stock = data.availability.strip().lower() in ("in_stock", "available", "instock", "true")
        recorded, status, _ = self.observation_service.record_observation_and_evaluate_alerts(
            db=db,
            listing_id=listing.id,
            price=data.price,
            in_stock=in_stock,
            captured_at=utc_now(),
            source="snapshot",
            user_id=user.id,
        )

        db.commit()
        db.refresh(snapshot)
        db.refresh(listing)

        # 4. Compute price summary from real accepted history.
        # Rule: Both count >= 3 AND span >= MIN_HISTORY_SPAN_DAYS (7 days) must hold.
        # Otherwise verdict is insufficient_data with reason (not_enough_observations or history_too_short) and tracking_since.
        settings = get_settings()
        # SQL aggregate: poori observation history load nahi hoti.
        stats = self.snapshot_repo.accepted_observation_stats(
            db, listing_id=listing.id
        )
        count = stats["count"]
        first_ts = stats["first_ts"]
        latest_ts = stats["latest_ts"]
        span_days = (
            (latest_ts - first_ts).total_seconds() / 86400.0
            if first_ts and latest_ts
            else 0.0
        )

        # Stats jahan data hai wahan hamesha sahi hisaab se aayenge
        # (count>0 par min/max/average null nahi); verdict alag se
        # imaandaar insufficient_data rahega jab tak count/span
        # kaafi na ho — stats dikhana deal ka daava nahi hai.
        if count < 3:
            price_summary = PriceSummary(
                verdict="insufficient_data",
                reason="not_enough_observations",
                tracking_since=first_ts,
                lowest_price=stats["min_price"],
                highest_price=stats["max_price"],
                average_price=stats["average_price"],
                observation_count=count,
            )
        elif span_days < float(settings.MIN_HISTORY_SPAN_DAYS):
            price_summary = PriceSummary(
                verdict="insufficient_data",
                reason="history_too_short",
                tracking_since=first_ts,
                lowest_price=stats["min_price"],
                highest_price=stats["max_price"],
                average_price=stats["average_price"],
                observation_count=count,
            )
        else:
            lowest = stats["min_price"]
            highest = stats["max_price"]
            avg = stats["average_price"]

            if data.price <= lowest:
                verdict = "good_deal"
            elif data.price >= highest:
                verdict = "expensive"
            else:
                verdict = "fair_price"

            price_summary = PriceSummary(
                verdict=verdict,
                reason=None,
                tracking_since=first_ts,
                lowest_price=lowest,
                highest_price=highest,
                average_price=avg,
                observation_count=count,
            )

        return SnapshotResponse(
            snapshot_id=snapshot.id,
            listing_id=listing.id,
            price_recorded=recorded,
            price_summary=price_summary,
        )

    def get_price_history(
        self,
        db: Session,
        listing_id: uuid.UUID,
        days: int = 30,
        resolution: str = "daily",
    ) -> Optional[PriceHistoryResponse]:
        settings = get_settings()
        listing = self.snapshot_repo.get_listing_by_id(db, listing_id=listing_id)
        if not listing:
            return None

        since = utc_now() - timedelta(days=days)
        # Count/span/min/max/avg SQL aggregate se (imaandaar kul count,
        # points bounded hon tab bhi); points daily bucket ya raw cap.
        stats = self.snapshot_repo.accepted_observation_stats(
            db, listing_id=listing_id, since=since
        )
        first_obs = self.snapshot_repo.get_first_accepted_observation(db, listing_id=listing_id)
        count = stats["count"]

        if resolution == "daily":
            # UTC din-bucket SQL me; session timezone par nirbhar nahi.
            points = self.snapshot_repo.get_daily_history_points(
                db,
                listing_id=listing_id,
                since=since,
                limit=settings.MAX_HISTORY_DAILY_POINTS,
            )
        else:
            points = self.snapshot_repo.get_history_observations(
                db, listing_id=listing_id, since=since
            )
        obs_items = sorted(
            (
                HistoryObservation(
                    price=o.price,
                    in_stock=o.in_stock,
                    captured_at=o.captured_at,
                )
                for o in points
            ),
            key=lambda x: x.captured_at,
        )

        first_ts = stats["first_ts"]
        latest_ts = stats["latest_ts"]
        span_days = (
            (latest_ts - first_ts).total_seconds() / 86400.0
            if first_ts and latest_ts
            else 0.0
        )
        if not count and first_obs:
            first_ts = first_obs.recorded_at or first_obs.captured_at

        first_seen_val = first_obs.captured_at if first_obs else None
        tracking_since_val = first_ts or (first_obs.recorded_at if first_obs else None)

        if count < 3:
            return PriceHistoryResponse(
                listing_id=listing_id,
                days=days,
                observations=obs_items,
                count=count,
                min=stats["min_price"],
                max=stats["max_price"],
                average=stats["average_price"],
                first_seen=first_seen_val,
                verdict="insufficient_data",
                reason="not_enough_observations",
                tracking_since=tracking_since_val,
            )

        if span_days < float(settings.MIN_HISTORY_SPAN_DAYS):
            return PriceHistoryResponse(
                listing_id=listing_id,
                days=days,
                observations=obs_items,
                count=count,
                min=stats["min_price"],
                max=stats["max_price"],
                average=stats["average_price"],
                first_seen=first_seen_val,
                verdict="insufficient_data",
                reason="history_too_short",
                tracking_since=tracking_since_val,
            )

        min_price = stats["min_price"]
        max_price = stats["max_price"]
        avg_price = stats["average_price"]
        latest_obs = self.snapshot_repo.get_latest_accepted_observation(
            db, listing_id=listing_id
        )
        latest_price = latest_obs.price if latest_obs else max_price

        if latest_price <= min_price:
            verdict = "good_deal"
        elif latest_price >= max_price:
            verdict = "expensive"
        else:
            verdict = "fair_price"

        return PriceHistoryResponse(
            listing_id=listing_id,
            days=days,
            observations=obs_items,
            count=count,
            min=min_price,
            max=max_price,
            average=avg_price,
            first_seen=first_seen_val,
            verdict=verdict,
            reason=None,
            tracking_since=tracking_since_val,
        )
