import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  SAARTHI_GREETING, SKILL_REGISTRY, routeSkill, isEmailIntent,
  advanceEmailSkill, stubEmailProvider,
  advanceShoppingRefinement, emptyRefinement, refinementChips,
  refinementSearchUrl, refinementVerifiedReply, LEDGER_LABELS,
  isHealthIntent, detectSpecialty, detectEmergency, advanceHealthSkill,
  healthChips, healthSearchUrl, healthVerifiedReply, buildHealthSummary,
  stubHealthBookingProvider, HEALTH_DISCLAIMER, EMERGENCY_REPLY,
} from '../src/skills/saarthiSkills.ts'

test('greeting is Yash wali exact Hinglish line, formal tone nahi', () => {
  assert.equal(SAARTHI_GREETING, 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?')
  assert.doesNotMatch(SAARTHI_GREETING, /sir|नमस्ते/)
  for (const label of Object.values(LEDGER_LABELS)) assert.doesNotMatch(label, /sir/i)
})

test('router: email, shopping refinement aur general sahi skill me jaate hain', () => {
  assert.equal(routeSkill('mujhe email draft karna hai'), 'email')
  assert.equal(routeSkill('leave application likh do'), 'email')
  assert.equal(routeSkill('Flipkart pe le chalo'), 'shopping')
  assert.equal(routeSkill('10,000 ke andar ghadi dilwao'), 'shopping')
  assert.equal(routeSkill('black colour me chahiye', 'shopping'), 'shopping')
  assert.equal(routeSkill('hr@example.com', 'email'), 'email')
  assert.equal(routeSkill('is phone ki battery kaisi hai'), 'general')
  assert.equal(isEmailIntent('email mat bhejo'), false)
  assert.ok(SKILL_REGISTRY.some((s) => s.id === 'email'))
  assert.ok(SKILL_REGISTRY.some((s) => s.id === 'shopping'))
})

test('email flow: recipient -> purpose -> details -> preview, Hinglish me slot filling', () => {
  let turn = advanceEmailSkill(null, 'mujhe email draft karna hai')
  assert.equal(turn.state.stage, 'collect_recipient')
  assert.match(turn.reply, /kisko bhejna hai/)
  assert.equal(turn.needsInput, true)

  turn = advanceEmailSkill(turn.state, 'hr@example.com')
  assert.equal(turn.state.stage, 'collect_purpose')
  assert.match(turn.reply, /kis kaam ke liye hai/)

  turn = advanceEmailSkill(turn.state, 'leave application')
  assert.equal(turn.state.stage, 'collect_details')

  turn = advanceEmailSkill(turn.state, 'kal ek din ki chhutti chahiye, ghar par kaam hai')
  assert.equal(turn.state.stage, 'preview')
  assert.equal(turn.state.draft?.recipient, 'hr@example.com')
  assert.equal(turn.state.draft?.subject, 'Leave application')
  assert.match(turn.state.draft!.body, /kal ek din ki chhutti/)
  assert.match(turn.reply, /Draft taiyaar hai/)
  assert.match(turn.reply, /bina aapke confirm kiye kabhi nahi bhejungi/)
  // Ledger white-box hai: suna -> samjha -> kar raha -> ho gaya
  assert.deepEqual(turn.ledger.map((e) => e.phase), ['heard', 'doing', 'verified'])
})

test('email ek hi line me recipient+purpose mile to seedha details poochhta hai', () => {
  const turn = advanceEmailSkill(null, 'hr@example.com ko leave application ka email draft kar do')
  assert.equal(turn.state.recipient, 'hr@example.com')
  assert.equal(turn.state.stage, 'collect_details')
})

test('email bhejna do-step confirm ke bina kabhi nahi hota, stub sach bolta hai', async () => {
  let turn = advanceEmailSkill(null, 'mujhe email draft karna hai')
  turn = advanceEmailSkill(turn.state, 'hr@example.com')
  turn = advanceEmailSkill(turn.state, 'leave application')
  turn = advanceEmailSkill(turn.state, 'kal chhutti chahiye')

  // Pehla "bhej do" sirf confirm maangta hai, bhejta nahi
  turn = advanceEmailSkill(turn.state, 'bhej do')
  assert.equal(turn.state.stage, 'collect_sender')
  assert.match(turn.reply, /Gmail se karna hai ya Outlook se/)
  turn = advanceEmailSkill(turn.state, 'Outlook se, yash@company.example se')
  assert.equal(turn.state.stage, 'awaiting_send_confirmation')
  assert.equal(turn.sendConfirmed, undefined)
  assert.match(turn.reply, /Pakka Outlook se yash@company.example/)

  // Confirm ki jagah kuch aur bola to draft safe rehta hai
  const unsure = advanceEmailSkill(turn.state, 'ruko sochta hoon')
  assert.equal(unsure.state.stage, 'preview')
  assert.equal(unsure.sendConfirmed, undefined)

  // Clear haan par hi sendConfirmed, aur stub provider "bhej diya" jhooth nahi bolta
  turn = advanceEmailSkill(turn.state, 'haan bhej do')
  assert.equal(turn.sendConfirmed, true)
  const result = await stubEmailProvider.send(turn.state.draft!)
  assert.equal(result.sent, false)
  assert.match(result.message, /bheja nahi gaya/)
  assert.equal(stubEmailProvider.connected, false)
})

test('email preview me edit aur recipient correction chalta hai', () => {
  let turn = advanceEmailSkill(null, 'email draft karna hai')
  turn = advanceEmailSkill(turn.state, 'hr@example.com')
  turn = advanceEmailSkill(turn.state, 'leave application')
  turn = advanceEmailSkill(turn.state, 'kal chhutti chahiye')
  turn = advanceEmailSkill(turn.state, 'edit: parso do din ki chhutti chahiye')
  assert.match(turn.state.draft!.body, /parso do din/)
  turn = advanceEmailSkill(turn.state, 'manager@example.com')
  assert.equal(turn.state.draft?.recipient, 'manager@example.com')
})

test('shopping refinement: Flipkart -> budget -> brand -> colour -> material, sab ek hi state me judta hai', () => {
  let turn = advanceShoppingRefinement(emptyRefinement(), 'Flipkart pe le chalo')
  assert.equal(turn.state.site, 'flipkart')
  assert.equal(turn.navigateUrl, 'https://www.flipkart.com/')
  assert.match(turn.reply, /Flipkart khol rahi hoon/)

  turn = advanceShoppingRefinement(turn.state, 'mujhe 10,000 ke andar ghadi dilwao')
  assert.equal(turn.state.query, 'watch')
  assert.equal(turn.state.budget, 10000)
  assert.match(turn.navigateUrl!, /flipkart\.com\/search\?q=/)
  assert.match(decodeURIComponent(turn.navigateUrl!), /watch under 10000/)
  // Retailer filter verify na hone ki baat saaf boli jaati hai
  assert.match(turn.reply, /site ka apna filter main abhi verify nahi kar paya/)

  turn = advanceShoppingRefinement(turn.state, 'Titan brand ki chahiye')
  assert.equal(turn.state.brand, 'Titan')
  assert.equal(turn.state.budget, 10000)

  turn = advanceShoppingRefinement(turn.state, 'black colour me chahiye')
  assert.equal(turn.state.colour, 'black')

  turn = advanceShoppingRefinement(turn.state, 'metal me chahiye')
  assert.equal(turn.state.material, 'metal')
  assert.deepEqual(refinementChips(turn.state).map((c) => c.key),
    ['site', 'query', 'budget', 'brand', 'colour', 'material'])
  assert.match(decodeURIComponent(refinementSearchUrl(turn.state)!), /Titan black metal watch under 10000/)
  assert.deepEqual(turn.ledger.map((e) => e.phase), ['heard', 'understood', 'doing'])
})

test('shopping correction aur undo: "black nahi white", phir pichla filter hatao', () => {
  let turn = advanceShoppingRefinement(emptyRefinement(), 'Flipkart pe le chalo')
  turn = advanceShoppingRefinement(turn.state, '5000 ke andar watch dilwao')
  turn = advanceShoppingRefinement(turn.state, 'black colour chahiye')
  turn = advanceShoppingRefinement(turn.state, 'black nahi, white chahiye')
  assert.equal(turn.state.colour, 'white')
  turn = advanceShoppingRefinement(turn.state, 'undo')
  assert.equal(turn.state.colour, 'black')
  assert.match(turn.reply, /pichla filter hata diya/)
})

test('site na ho to pehle site poochhta hai, andaza nahi lagata', () => {
  const turn = advanceShoppingRefinement(emptyRefinement(), '10 hazar ke andar ghadi dilwao')
  assert.equal(turn.state.budget, 10000)
  assert.equal(turn.navigateUrl, undefined)
  assert.equal(turn.needsInput, true)
  assert.match(turn.reply, /Flipkart par dekhein ya Amazon par/)
})

test('verified narration sirf observed outcome ke baad, fail par sach', () => {
  let turn = advanceShoppingRefinement(emptyRefinement(), 'Flipkart pe le chalo')
  turn = advanceShoppingRefinement(turn.state, '10000 ke andar ghadi dilwao')
  assert.match(refinementVerifiedReply(turn.state, true), /Ho gaya, search khul gaya/)
  assert.match(refinementVerifiedReply(turn.state, false), /confirm nahi ho paya/)
  assert.doesNotMatch(refinementVerifiedReply(turn.state, false), /^Ho gaya/)
})

test('samajh na aaye to state kharab nahi karta, Hinglish me poochhta hai', () => {
  let turn = advanceShoppingRefinement(emptyRefinement(), 'Flipkart pe le chalo')
  const before = turn.state
  turn = advanceShoppingRefinement(before, 'kuch accha sa dikhao')
  assert.equal(turn.state, before)
  assert.match(turn.reply, /samajh nahi aaya/)
})

test('chip hatana: colour hatao se sirf colour jaata hai, baaki state bacha rehta hai', () => {
  let turn = advanceShoppingRefinement(emptyRefinement(), 'Flipkart pe le chalo')
  turn = advanceShoppingRefinement(turn.state, '10000 ke andar ghadi dilwao')
  turn = advanceShoppingRefinement(turn.state, 'black colour chahiye')
  turn = advanceShoppingRefinement(turn.state, 'colour hatao')
  assert.equal(turn.state.colour, undefined)
  assert.equal(turn.state.budget, 10000)
  assert.match(turn.reply, /colour filter hata diya/)
})

/* ---------------- Phase 2: hospital / doctor skill ---------------- */

test('health router: dikkat/doctor wali baat health skill me, shopping/email disturb nahi', () => {
  assert.equal(routeSkill('mujhe daant me dard hai, nearby acha doctor suggest karo'), 'health')
  assert.equal(routeSkill('bukhar hai, doctor ko dikhana hai'), 'health')
  assert.equal(routeSkill('Rohini, Delhi', 'health'), 'health')
  assert.equal(routeSkill('kal subah', 'health'), 'health')
  assert.equal(routeSkill('mujhe email draft karna hai'), 'email')
  assert.equal(routeSkill('10,000 ke andar ghadi dilwao'), 'shopping')
  assert.equal(routeSkill('is phone ki battery kaisi hai'), 'general')
  assert.equal(isHealthIntent('doctor nahi chahiye'), false)
  assert.ok(SKILL_REGISTRY.some((s) => s.id === 'health' && s.examples.some((e) => /doctor suggest karo/.test(e))))
})

test('specialty mapping: dikkat se sahi type ka doctor, diagnosis kabhi nahi', () => {
  assert.match(detectSpecialty('daant me dard hai')!.label, /dentist/)
  assert.match(detectSpecialty('aankh me dard aur dhundla dikh raha hai')!.label, /eye specialist/)
  assert.match(detectSpecialty('bukhar aur sardi hai')!.label, /General physician/)
  assert.match(detectSpecialty('ghutne ka dard hai')!.label, /orthopedic/)
  assert.match(detectSpecialty('skin par khujli aur daane hain')!.label, /dermatologist/)
  assert.match(detectSpecialty('bachche ko bukhar hai')!.label, /pediatrician/)
  assert.match(detectSpecialty('pet dard aur acidity hai')!.label, /gastroenterologist/)
  assert.equal(detectSpecialty('dentist ko dikhana hai')!.explicit, true)
  assert.equal(detectSpecialty('kuch ajeeb lag raha hai'), undefined)
  // Guardrail: disclaimer me diagnosis aur dawa dono saaf mana hain
  assert.match(HEALTH_DISCLAIMER, /diagnosis nahi kar sakti/)
  assert.match(HEALTH_DISCLAIMER, /dawa bhi suggest nahi karungi/)
  assert.doesNotMatch(HEALTH_DISCLAIMER, /\bsir\b/i)
})

test('emergency red-flag: booking flow rukta hai, 112/108 ki salah Hinglish me', () => {
  for (const line of ['seene me dard ho raha hai', 'saans lene me dikkat hai', 'wo behosh ho gaya',
    'bahut khoon beh raha hai', 'muh tedha ho gaya hai', 'tez bukhar hai aur confusion ho raha hai']) {
    assert.ok(detectEmergency(line), line)
    assert.equal(routeSkill(line), 'health')
    const turn = advanceHealthSkill(null, line)
    assert.equal(turn.state.stage, 'done')
    assert.equal(turn.state.emergency, true)
    assert.match(turn.reply, /112 ya 108/)
    assert.match(turn.reply, /wait bilkul mat karo/)
    assert.equal(turn.navigateUrl, undefined)
    assert.equal(turn.bookingConfirmed, undefined)
  }
  assert.match(EMERGENCY_REPLY, /Main doctor nahi hoon/)
  // Beech flow me haalat bigde to bhi emergency hi pehle
  let turn = advanceHealthSkill(null, 'bukhar hai doctor dikhana hai')
  turn = advanceHealthSkill(turn.state, 'ab seene me dard bhi ho raha hai')
  assert.equal(turn.state.emergency, true)
})

test('health flow: dikkat -> specialty confirm -> area -> options screen par, ek sawal ek baar me', () => {
  let turn = advanceHealthSkill(null, 'mujhe daant me dard hai, nearby acha doctor suggest karo')
  assert.equal(turn.state.stage, 'confirm_specialty')
  assert.match(turn.state.problem!, /daant me dard/)
  assert.match(turn.reply, /diagnosis nahi kar sakti/)
  assert.match(turn.reply, /dentist.*dikhana sahi rahega/)
  assert.equal(turn.navigateUrl, undefined)

  turn = advanceHealthSkill(turn.state, 'haan')
  assert.equal(turn.state.stage, 'collect_area')
  assert.match(turn.reply, /kis area ya city/)
  assert.match(turn.reply, /location nahi le raha/)

  // "nearby" bolne se area invent nahi hota
  const vague = advanceHealthSkill(turn.state, 'nearby hi')
  assert.equal(vague.state.stage, 'collect_area')
  assert.equal(vague.state.area, undefined)

  turn = advanceHealthSkill(turn.state, 'Rohini, Delhi')
  assert.equal(turn.state.stage, 'options_shown')
  assert.match(turn.navigateUrl!, /google\.com\/maps\/search/)
  assert.match(decodeURIComponent(turn.navigateUrl!), /dentist near Rohini, Delhi/)
  assert.match(turn.reply, /rating ya naam nahi banaungi/)
  assert.deepEqual(healthChips(turn.state).map((c) => c.key), ['dikkat', 'specialty', 'area'])
  assert.deepEqual(turn.ledger.map((e) => e.phase), ['heard', 'understood', 'doing'])
  assert.equal(healthSearchUrl(turn.state), turn.navigateUrl)
})

test('ek line me dikkat+area mile to sawal skip, explicit dentist par confirm bhi skip', () => {
  let turn = advanceHealthSkill(null, 'mujhe bukhar hai, main Rohini Delhi me hoon, doctor suggest karo')
  assert.equal(turn.state.area, 'Rohini Delhi')
  assert.equal(turn.state.stage, 'confirm_specialty')
  turn = advanceHealthSkill(turn.state, 'haan')
  assert.equal(turn.state.stage, 'options_shown')
  assert.match(decodeURIComponent(turn.navigateUrl!), /general physician near Rohini Delhi/)

  const direct = advanceHealthSkill(null, 'Andheri Mumbai me dentist ko dikhana hai')
  assert.equal(direct.state.specialtyConfirmed, true)
  assert.equal(direct.state.stage, 'options_shown')
})

test('options ke baad: appointment haan -> choice -> date/time -> naam -> phone -> summary', () => {
  let turn = advanceHealthSkill(null, 'daant me dard hai, Rohini Delhi me dentist dikhana hai')
  assert.equal(turn.state.stage, 'options_shown')

  // Budget refinement wahi search refine karta hai, fee filter ka jhooth nahi
  turn = advanceHealthSkill(turn.state, '500 ke andar wala dikhao')
  assert.equal(turn.state.budget, 500)
  assert.equal(turn.state.stage, 'options_shown')
  assert.match(turn.reply, /fee ka filter main verify nahi kar paya/)

  turn = advanceHealthSkill(turn.state, 'haan appointment schedule karni hai')
  assert.equal(turn.state.stage, 'collect_choice')
  assert.match(turn.reply, /kaun se doctor ya hospital/)
  assert.match(turn.reply, /naam khud se nahi banaungi/)

  turn = advanceHealthSkill(turn.state, 'pehla wala')
  assert.equal(turn.state.choice, 'Screen par dikha option 1')
  assert.equal(turn.state.stage, 'collect_datetime')

  turn = advanceHealthSkill(turn.state, 'kal subah')
  assert.equal(turn.state.preferredTime, 'kal subah')
  assert.equal(turn.state.stage, 'collect_patient_name')

  turn = advanceHealthSkill(turn.state, 'naam hai Yash')
  assert.equal(turn.state.patientName, 'Yash')
  assert.equal(turn.state.stage, 'collect_phone')
  assert.match(turn.reply, /skip/)

  // Galat number par dobara poochhta hai, summary nahi banata
  const bad = advanceHealthSkill(turn.state, '12345')
  assert.equal(bad.state.stage, 'collect_phone')
  assert.equal(bad.state.phone, undefined)

  turn = advanceHealthSkill(turn.state, '9876543210')
  assert.equal(turn.state.stage, 'summary')
  assert.match(turn.reply, /Appointment ki summary/)
  assert.match(turn.reply, /bina aapke confirm kiye kabhi book nahi karungi/)
  const summary = buildHealthSummary(turn.state)
  assert.match(summary, /Phone: ••••3210/)
  assert.doesNotMatch(summary, /9876543210/)
  assert.match(summary, /slot ka vaada nahi kar sakti/)
})

test('booking do-step confirm ke bina kabhi nahi, stub token ka jhooth nahi bolta', async () => {
  let turn = advanceHealthSkill(null, 'bukhar hai, Rohini Delhi me general physician dikhana hai')
  turn = advanceHealthSkill(turn.state, 'dusra wala')
  turn = advanceHealthSkill(turn.state, 'jo pehle mile')
  turn = advanceHealthSkill(turn.state, 'Yash')
  turn = advanceHealthSkill(turn.state, 'skip')
  assert.equal(turn.state.stage, 'summary')
  assert.equal(turn.state.phone, undefined)

  // Summary me edit chalta hai
  turn = advanceHealthSkill(turn.state, 'time badlo kal shaam')
  assert.equal(turn.state.preferredTime, 'kal shaam')
  assert.equal(turn.state.stage, 'summary')

  // Pehla "book kar do" sirf confirm maangta hai
  turn = advanceHealthSkill(turn.state, 'book kar do')
  assert.equal(turn.state.stage, 'awaiting_booking_confirmation')
  assert.equal(turn.bookingConfirmed, undefined)
  assert.match(turn.reply, /Pakka book kar doon/)

  // Confirm ki jagah kuch aur bola to summary safe
  const unsure = advanceHealthSkill(turn.state, 'ruko sochta hoon')
  assert.equal(unsure.state.stage, 'summary')
  assert.equal(unsure.bookingConfirmed, undefined)

  turn = advanceHealthSkill(turn.state, 'haan book kar do')
  assert.equal(turn.bookingConfirmed, true)
  const result = await stubHealthBookingProvider.book(buildHealthSummary(turn.state))
  assert.equal(result.booked, false)
  assert.match(result.message, /book NAHI hui hai/)
  assert.match(result.message, /call karke/)
  assert.doesNotMatch(result.message, /token number hai|appointment confirm ho gayi/)
  assert.equal(stubHealthBookingProvider.connected, false)
})

test('correction, chip-remove aur undo health flow me bhi chalte hain', () => {
  let turn = advanceHealthSkill(null, 'daant me dard hai, doctor suggest karo')
  assert.equal(turn.state.stage, 'confirm_specialty')
  // "yeh nahi" par type dobara poochhta hai, dikkat bachi rehti hai
  turn = advanceHealthSkill(turn.state, 'yeh nahi')
  assert.equal(turn.state.specialty, undefined)
  assert.match(turn.state.problem!, /daant/)
  turn = advanceHealthSkill(turn.state, 'aankh ke doctor')
  assert.match(turn.state.specialty!, /eye specialist/)
  assert.equal(turn.state.stage, 'collect_area')

  turn = advanceHealthSkill(turn.state, 'Rohini, Delhi')
  assert.equal(turn.state.stage, 'options_shown')
  turn = advanceHealthSkill(turn.state, 'area hatao')
  assert.equal(turn.state.area, undefined)
  assert.equal(turn.state.stage, 'collect_area')
  turn = advanceHealthSkill(turn.state, 'undo')
  assert.equal(turn.state.area, 'Rohini, Delhi')
  assert.equal(turn.state.stage, 'options_shown')
  assert.match(turn.navigateUrl!, /google\.com\/maps/)
})

test('appointment nahi karni to options dikha ke baat khatm, verified narration sach bolta hai', () => {
  let turn = advanceHealthSkill(null, 'bukhar hai, Rohini Delhi me general physician dikhana hai')
  assert.match(healthVerifiedReply(turn.state, true), /options screen par aa gaye/)
  assert.match(healthVerifiedReply(turn.state, true), /Appointment schedule karni hai\?/)
  assert.match(healthVerifiedReply(turn.state, false), /confirm nahi ho paya/)
  assert.doesNotMatch(healthVerifiedReply(turn.state, false), /^Ho gaya/)
  turn = advanceHealthSkill(turn.state, 'nahi, sirf dekhna tha')
  assert.equal(turn.state.stage, 'done')
  assert.equal(turn.bookingConfirmed, undefined)
  assert.match(turn.reply, /appointment nahi karte/)
})

test('generic "doctor suggest karo" par pehle dikkat poochhta hai, Hinglish tone har jagah', () => {
  const turn = advanceHealthSkill(null, 'nearby acha doctor suggest karo')
  assert.equal(turn.state.stage, 'collect_problem')
  assert.match(turn.reply, /dikkat kya ho rahi hai/)
  assert.match(turn.reply, /diagnosis nahi kar sakti/)
  for (const entry of turn.ledger) assert.doesNotMatch(entry.message, /\bsir\b/i)
  assert.doesNotMatch(turn.reply, /\bsir\b/i)
})
