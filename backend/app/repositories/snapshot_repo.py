import decimal
import uuid
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.product import Listing, PriceObservation, ProductSnapshot


class SnapshotRepository:
    def get_listing_by_id(
        self,
        db: Session,
        listing_id: uuid.UUID,
    ) -> Optional[Listing]:
        stmt = select(Listing).where(Listing.id == listing_id)
        return db.scalars(stmt).first()

    def get_listing_by_identity(
        self,
        db: Session,
        retailer: str,
        retailer_product_id: str,
    ) -> Optional[Listing]:
        stmt = select(Listing).where(
            Listing.retailer == retailer,
            Listing.retailer_product_id == retailer_product_id,
        )
        return db.scalars(stmt).first()

    def create_listing(
        self,
        db: Session,
        retailer: str,
        retailer_product_id: str,
        title: str,
        url: Optional[str] = None,
    ) -> Listing:
        """Race-safe upsert: do concurrent snapshot ek hi naye product
        par aayein to ek jeetega, dusra usi row ko payega — unique
        violation par 500 kabhi nahi. First-write-wins title/url."""
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = (
            pg_insert(Listing)
            .values(
                id=uuid.uuid4(),
                retailer=retailer,
                retailer_product_id=retailer_product_id,
                title=title,
                url=url,
            )
            .on_conflict_do_nothing(
                constraint="uq_listings_retailer_product_id"
            )
            .returning(Listing)
        )
        listing = db.scalars(stmt).first()
        if listing is None:
            listing = self.get_listing_by_identity(
                db, retailer=retailer, retailer_product_id=retailer_product_id
            )
        assert listing is not None
        db.flush()
        return listing

    def update_listing(
        self,
        db: Session,
        listing: Listing,
        title: Optional[str] = None,
        url: Optional[str] = None,
    ) -> Listing:
        # Shared catalogue rows are first-write-wins: a later snapshot from
        # any (possibly anonymous) user must not deface another product's
        # title/URL. Only empty fields are filled in.
        if title and not listing.title:
            listing.title = title
        if url and not listing.url:
            listing.url = url
        db.flush()
        return listing

    def create_snapshot(
        self,
        db: Session,
        user_id: uuid.UUID,
        listing_id: uuid.UUID,
        captured_price: decimal.Decimal,
        availability: str,
        document_id: Optional[str] = None,
        missing_fields: Optional[List[str]] = None,
    ) -> ProductSnapshot:
        snapshot = ProductSnapshot(
            user_id=user_id,
            listing_id=listing_id,
            captured_price=captured_price,
            availability=availability,
            document_id=document_id,
            missing_fields=missing_fields or [],
        )
        db.add(snapshot)
        db.flush()
        return snapshot

    def get_snapshot_by_id(
        self,
        db: Session,
        snapshot_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> Optional[ProductSnapshot]:
        stmt = (
            select(ProductSnapshot)
            .options(selectinload(ProductSnapshot.listing))
            .where(
                ProductSnapshot.id == snapshot_id,
                ProductSnapshot.user_id == user_id,
            )
        )
        return db.scalars(stmt).first()

    def has_identical_price_observation_since(
        self,
        db: Session,
        listing_id: uuid.UUID,
        price: decimal.Decimal,
        since: datetime,
    ) -> bool:
        stmt = select(PriceObservation.id).where(
            PriceObservation.listing_id == listing_id,
            PriceObservation.price == price,
            PriceObservation.recorded_at >= since,
        )
        return db.scalars(stmt).first() is not None

    def get_latest_accepted_observation(
        self,
        db: Session,
        listing_id: uuid.UUID,
    ) -> Optional[PriceObservation]:
        stmt = (
            select(PriceObservation)
            .where(
                PriceObservation.listing_id == listing_id,
                PriceObservation.status == "accepted",
            )
            .order_by(PriceObservation.captured_at.desc())
        )
        return db.scalars(stmt).first()

    def accepted_observation_stats(
        self,
        db: Session,
        listing_id: uuid.UUID,
        since: Optional[datetime] = None,
    ) -> dict:
        """Count/min/max/avg/span ek SQL aggregate se — poori history
        Python me kabhi load nahi hoti, chahe lakhon rows hon."""
        ts = func.coalesce(
            PriceObservation.recorded_at, PriceObservation.captured_at
        )
        stmt = select(
            func.count(),
            func.min(PriceObservation.price),
            func.max(PriceObservation.price),
            func.avg(PriceObservation.price),
            func.min(ts),
            func.max(ts),
        ).where(
            PriceObservation.listing_id == listing_id,
            PriceObservation.status == "accepted",
        )
        if since is not None:
            stmt = stmt.where(PriceObservation.captured_at >= since)
        count, lowest, highest, average, first_ts, latest_ts = db.execute(
            stmt
        ).one()
        return {
            "count": int(count or 0),
            "min_price": lowest,
            "max_price": highest,
            "average_price": (
                decimal.Decimal(str(average)).quantize(decimal.Decimal("0.01"))
                if average is not None
                else None
            ),
            "first_ts": first_ts,
            "latest_ts": latest_ts,
        }

    def get_daily_history_points(
        self,
        db: Session,
        listing_id: uuid.UUID,
        since: datetime,
        limit: int = 365,
    ) -> List[PriceObservation]:
        """Har UTC din ka sabse sasta accepted point, SQL me hi
        (DISTINCT ON): din ke andar sabse kam keemat, tie par sabse
        pehla. Purana Python bucketing wala vyavhaar waisa hi."""
        day = func.date_trunc(
            "day", func.timezone("UTC", PriceObservation.captured_at)
        )
        stmt = (
            select(PriceObservation)
            .where(
                PriceObservation.listing_id == listing_id,
                PriceObservation.status == "accepted",
                PriceObservation.captured_at >= since,
            )
            .distinct(day)
            .order_by(
                day.asc(),
                PriceObservation.price.asc(),
                PriceObservation.captured_at.asc(),
            )
            .limit(max(1, min(limit, 3650)))
        )
        return list(db.scalars(stmt).all())

    def get_history_observations(
        self,
        db: Session,
        listing_id: uuid.UUID,
        since: datetime,
        limit: int = 1000,
    ) -> List[PriceObservation]:
        """Raw points bounded: sabse naye `limit` points, purane-se-naya
        kram me. Kul count stats aggregate se imaandaar rehta hai."""
        bounded = max(1, min(limit, 5000))
        stmt = (
            select(PriceObservation)
            .where(
                PriceObservation.listing_id == listing_id,
                PriceObservation.status == "accepted",
                PriceObservation.captured_at >= since,
            )
            .order_by(
                PriceObservation.captured_at.desc(), PriceObservation.id.desc()
            )
            .limit(bounded)
        )
        rows = list(db.scalars(stmt).all())
        rows.reverse()
        return rows

    def get_first_accepted_observation(
        self,
        db: Session,
        listing_id: uuid.UUID,
    ) -> Optional[PriceObservation]:
        stmt = (
            select(PriceObservation)
            .where(
                PriceObservation.listing_id == listing_id,
                PriceObservation.status == "accepted",
            )
            .order_by(PriceObservation.captured_at.asc())
        )
        return db.scalars(stmt).first()

    def has_user_snapshot_for_listing(
        self,
        db: Session,
        user_id: uuid.UUID,
        listing_id: uuid.UUID,
    ) -> bool:
        stmt = select(ProductSnapshot.id).where(
            ProductSnapshot.user_id == user_id,
            ProductSnapshot.listing_id == listing_id,
        )
        return db.scalars(stmt).first() is not None

    def create_price_observation(
        self,
        db: Session,
        listing_id: uuid.UUID,
        price: decimal.Decimal,
        in_stock: bool,
        status: str = "accepted",
        source: str = "snapshot",
        user_id: Optional[uuid.UUID] = None,
        captured_at: Optional[datetime] = None,
        recorded_at: Optional[datetime] = None,
    ) -> PriceObservation:
        now = datetime.now(timezone.utc)
        obs = PriceObservation(
            listing_id=listing_id,
            price=price,
            in_stock=in_stock,
            status=status,
            source=source,
            user_id=user_id,
            captured_at=captured_at or now,
            recorded_at=recorded_at or now,
        )
        db.add(obs)
        db.flush()
        return obs
