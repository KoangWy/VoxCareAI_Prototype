# VoxCom Customer Service Policy

**Fictional demo policy, version 3.0-demo (policy table 3.0, approved 22 November 2026).** Market: Vietnam. Language: English. Channel: VoxCare voice customer service. Scope: consumer electronics and home appliances.

> **Notice.** VoxCom is a fictional retailer created for the VoxCare AI project (HCMUT, Specialised Project report, Group 33, November 2026). These terms are demo business terms written for the prototype. They are not the terms of any real company or manufacturer, not legal advice and not a statement of statutory consumer rights. Every clause below is loaded into the VoxCare policy corpus and is the only policy text the assistant may quote.

## How this policy is used

- The VoxCare assistant answers policy questions only from the clauses below, and names the clause it relies on. When no clause matches, it says that VoxCom has no published policy on the topic and offers human support.
- The six business decisions that were open in the report (OPD-01 to OPD-06, Table 5.9) are decided: OPD-03 on 20 November 2026 and the other five on 22 November 2026, with policy table 3.0. The decided rules are in clauses 4.2 (OPD-01), 4.4 (OPD-02), 5.3 (OPD-03), 6.1 (OPD-04), 1.4 (OPD-05) and 1.1 (OPD-06). On those topics the assistant still answers with a fixed line written from the clause, never with its own wording.
- Order, delivery and account data come from VoxCom's order system at the time of the call, never from this text.
- Business rules R1 to R4 (report §4.1.4) are enforced by the system itself, whatever the conversation; clauses 5.3, 5.4 and 6.1 describe them for customers.

Each clause carries a machine-readable marker (an HTML comment) that `scripts/sync_policy_corpus.py` turns into the corpus file `src/voxcare/domain/data/policies.json`. Edit the text here, then rebuild. The Vietnamese text of every clause is kept in `src/voxcare/domain/data/policies_vi.json`.

## 1. Delivery

### Clause 1.1 — Standard Delivery Radius and Distance Surcharge
<!-- policy id=POL-SHIP-001 category=SHIPPING products=ALL brands=ALL conditions="cart subtotal, distance and appliance terms in clause" -->

Complimentary standard ground delivery is provided for customer purchase orders with a cart subtotal exceeding 500,000 VND within a 10 km radial distance from the nearest VoxCom fulfillment hub; a cart of 500,000 VND or less pays 30,000 VND. For delivery destinations situated between 10 km and 30 km from the hub, a distance logistics surcharge of 10,000 VND/km applies for standard appliances, for each km beyond the first 10 km. Distance is measured from the nearest VoxCom warehouse to the delivery ward or commune and is calculated at checkout; an order shipped from several warehouses pays one delivery fee, based on the farthest warehouse. Standard delivery covers up to 30 km. For deliveries beyond 30 km, VoxCom quotes the regional freight fee before the order is confirmed, and you may cancel free of charge if you do not accept the quote.

### Clause 1.2 — Bulky Appliance Handling, Stair Carry and Cash on Delivery
<!-- policy id=POL-SHIP-002 category=SHIPPING products=ALL brands=ALL conditions="bulky thresholds, building access and payment method in clause" -->

Major bulky appliances (refrigerators over 300L, washing machines over 9kg, and television displays over 55 inches) are dispatched with dedicated 2-person delivery handling. In residential premises lacking functional freight elevator access, manual stair carriage incurs an auxiliary handling fee of 50,000 VND/floor commencing from the second floor. If the floor or elevator details differ from what was declared, delivery staff quote the difference and continue only if you agree. If the access route is too narrow to bring the item up, VoxCom first explains the option of a crane or hoist and its third-party cost from the partner's quote; you accept it, change the delivery location or cancel free of charge. Delivery staff do not remove doors, railings or window frames. Cash on Delivery (COD) payment is authorized up to a ceiling of 20,000,000 VND per order. Exterior carton unboxing inspection for cosmetic transit damage is permitted prior to payment collection.

### Clause 1.3 — Carriers, Delivery Tracking and Failed Delivery Attempts
<!-- policy id=POL-SHIP-003 category=SHIPPING products=ALL brands=ALL conditions="carrier status and delivery attempts in clause" -->

Orders are confirmed between 08:00 and 21:00; an order placed after 21:00 is confirmed the next morning. VoxCom hands parcels to partner carriers such as GHN, GHTK, J&T Express, SPX Express and Viettel Post. Delivery status and the estimated delivery date are read from the carrier's records at the time of your call; when the carrier has not provided an estimate yet, none is given, and you receive an SMS once delivery is scheduled. If the carrier cannot reach you or cannot access the address, delivery is attempted again; after three failed attempts the parcel is returned to VoxCom. Deliveries beyond 30 km are carried by regional freight partners and take 2 to 6 working days after the order is confirmed.

### Clause 1.4 — Reporting a Problem During Delivery and Cosmetic Damage
<!-- policy id=POL-SHIP-004 category=SHIPPING products=ALL brands=ALL conditions="when the damage is found or reported, photos, transit damage confirmed" -->

You can report a problem that happens during delivery or installation, such as damaged packaging, a wrong or missing item, or the conduct of delivery staff, through VoxCare, the VoxCom hotline 1800 6868 or Support on the website; every report gets a ticket number. Recording a report is not by itself a decision on replacement or compensation. Items that need installation are checked for cosmetic damage together with the technician before installation. Cosmetic damage such as a dent or scratch found at delivery or before installation: you may refuse the item or get a free replacement. Reported within 48 hours of delivery with photos of the packaging and the product, and confirmed as transit damage: a 1-for-1 exchange, or you keep the item with a voucher of 5% of the invoice price, up to 500,000 VND. After 48 hours, cosmetic damage is no longer considered, but the functional warranty still applies. Keep the carton, foam and accessories for 30 days in case of a return.

## 2. Installation

### Clause 2.1 — Complimentary Standard Installation Scope
<!-- policy id=POL-INST-001 category=INSTALLATION products=TV_AV,WASHING_MACHINE,REFRIGERATOR,AIR_CONDITIONER brands=ALL conditions="standard installation tasks in clause" -->

Standard complimentary installation service covers table-top pedestal assembly for television displays, factory water inlet and drainage hose connections for washing machines, and level positioning with initial electrical power-on test for refrigerators. For wall-mounted air conditioners, installation labor is free, including the 3 m of copper pipe and cable supplied with the unit; the outdoor-unit bracket, pipe beyond 3 m and a dedicated circuit breaker are charged per the price list in Clause 2.4.

### Clause 2.2 — Wall Mounting, Drilling and Auxiliary Materials
<!-- policy id=POL-INST-002 category=INSTALLATION products=TV_AV,AIR_CONDITIONER brands=ALL conditions="auxiliary work priced per schedule; quote and confirmation first" -->

Structural masonry drilling, specialized wall-mount brackets, and air-conditioning copper piping exceeding the factory-bundled 3m length are billed strictly according to VoxCom's published auxiliary materials price schedule in Clause 2.4. Service technicians are mandated to provide an itemized printed or digital quotation and obtain oral or signed customer confirmation prior to commencing drilling or installation. Every payment gets a receipt.

### Clause 2.3 — Installation Appointments
<!-- policy id=POL-INST-003 category=INSTALLATION products=TV_AV,WASHING_MACHINE,REFRIGERATOR,AIR_CONDITIONER brands=ALL conditions="eligible product groups, valid slots, technician not yet departed" -->

Installation is an included service only for eligible product groups. An appointment is booked in one of the time slots VoxCom offers for your address, and it must not clash with the delivery of the same order. You choose a slot, not a particular technician. Any installation fee and whether your product is eligible are explained before you confirm. An appointment can be changed until the technician has departed for your address; after that, VoxCom staff handle the change. Please give the correct phone number, address, floor and elevator status, be present or name someone to receive the technician during the slot, and prepare power, water and a clear access route. In an apartment building, you obtain the building management's approval for the work and any wall drilling before the installation date.

### Clause 2.4 — Auxiliary Price List, Site Survey, Removal and Relocation
<!-- policy id=POL-INST-004 category=INSTALLATION products=TV_AV,AIR_CONDITIONER brands=ALL conditions="reference prices, VAT included; quoted and agreed before work" -->

VoxCom's published auxiliary price list (reference prices, VAT included): a site survey before purchase costs 100,000 VND per visit and is deducted from the service fee if you buy within 7 days. Air-conditioner copper pipe beyond the bundled 3 m, with insulation and tape, costs 200,000 VND per meter for 1 to 1.5 HP units and 250,000 VND per meter for 2 to 2.5 HP units; extra power cable 15,000 VND per meter; extra drain hose 10,000 VND per meter; a standard outdoor-unit bracket 200,000 VND per set; a dedicated circuit breaker 150,000 VND. A fixed TV wall bracket, mounting included, costs 250,000 VND up to 55 inches and 400,000 VND above 55 inches; a swivel TV wall bracket 600,000 VND. Drilling costs 30,000 VND per hole in brick and 60,000 VND per hole in concrete; chasing a wall for concealed piping 80,000 VND per meter, plaster finishing not included. Removing an old wall-mounted air conditioner costs 200,000 VND; removing and reinstalling one at the same address 600,000 VND, new materials not included; cleaning it when reinstalling 150,000 VND. Crane, scaffolding or rope access is priced by the partner's quote and done only with your agreement. Removal and reinstallation are also available for units not bought from VoxCom; the technician checks the unit before starting, and VoxCom does not warrant its parts.

### Clause 2.5 — Installation Workmanship Warranty
<!-- policy id=POL-INST-005 category=INSTALLATION products=TV_AV,WASHING_MACHINE,REFRIGERATOR,AIR_CONDITIONER brands=ALL conditions="12 months from the installation date; installation work only" -->

Faults in VoxCom's installation work, such as water leaking at a joint, refrigerant gas leaking at a connector or a loose bracket, are fixed free of charge for 12 months from the installation date. This covers the installation work only; a fault in the product itself follows the brand warranty in section 3.

## 3. Warranty

Warranty terms follow the brand of the product asked about; VoxCom does not apply one general warranty to every brand.

### Clause 3.1 — Samsung Brand Warranty
<!-- policy id=POL-WAR-001 category=WARRANTY products=ALL brands=Samsung conditions="purchase date, component and product size in clause" -->

Samsung consumer electronics feature a 24-month comprehensive manufacturer warranty from the official date of purchase. For Digital Inverter components (refrigerator compressors and washing machine motors), warranty duration is tiered by purchase date in alignment with official manufacturer terms: (1) Products purchased between 01/11/2022 and 31/03/2026: 20-year warranty on Digital Inverter compressor/motor. (2) Products purchased from 01/04/2026 onward: 10-year warranty on Digital Inverter compressor/motor. In-home certified technician dispatch is provided for television displays 43 inches and above and all major domestic appliances. Warranty strictly excludes physical display panel impact cracks, liquid or moisture ingress, lightning surges, and unauthorized chassis disassembly.

### Clause 3.2 — LG Brand Warranty
<!-- policy id=POL-WAR-002 category=WARRANTY products=ALL brands=LG conditions="component, screen size and refrigerator capacity in clause" -->

LG consumer electronics carry a 24-month comprehensive parts and labor warranty, with in-home service for major appliances. Inverter Direct Drive washing machine motors and Smart Inverter refrigerator compressors carry a 10-year extended component warranty. In-home warranty inspection is complimentary within metropolitan municipal boundaries for major appliances. LG televisions under 32 inches and refrigerators under 70 liters are serviced at an authorized LG service center: the customer brings the product in.

### Clause 3.3 — Panasonic Brand Warranty
<!-- policy id=POL-WAR-003 category=WARRANTY products=ALL brands=Panasonic conditions="country of origin and component in clause" -->

The standard warranty period for Panasonic domestic appliances depends on the product's country of origin, as printed on its warranty card: 24, 36 or 12 months. The period for a specific model is confirmed from its serial number before service. Panasonic Inverter refrigerator compressors are warranted for 12 years; washing machine motors are warranted for 10 years. Official service dispatch is arranged via authorized service centers or customer hotline 1800 1593.

### Clause 3.4 — Requesting Warranty Service
<!-- policy id=POL-WAR-004 category=WARRANTY products=ALL brands=ALL conditions="verified access, eligible product, order on record" -->

VoxCom is your single point of contact for warranty service; you do not need to contact the brand yourself. To find the purchase, VoxCom needs only the phone number used for the order or the order code; a paper invoice or warranty card is not required. VoxCom first verifies that the order is yours, then needs the product, its serial number and a description of the fault. VoxCare may ask up to three questions to narrow the fault; if the cause is still unclear, the request goes to a VoxCom specialist with your answers so you do not have to repeat them. Accepting a request is not approval of a repair or a replacement: VoxCom or the brand's authorized service center decides after inspecting the product, and reports the status of the request to you.

### Clause 3.5 — Repair Time Commitment in the First 12 Months
<!-- policy id=POL-WAR-005 category=WARRANTY products=ALL brands=ALL conditions="first 12 months after delivery; 15-day repair; repeat fault within 30 days" -->

During the first 12 months after delivery, VoxCom commits to completing a repair within 15 days of VoxCom or the brand's service center receiving the product. If the repair takes longer than 15 days, or the same fault comes back within 30 days of the repair, you may choose an exchange for the same model or a return with refund, at half the fee set in Clause 4.5. From month 13, the brand terms in clauses 3.1 to 3.3 apply.

## 4. Returns, Exchanges and Refunds

### Clause 4.1 — 30-Day 1-for-1 Defective Replacement Window
<!-- policy id=POL-RET-001 category=RETURNS products=ALL brands=ALL conditions="delivery date, technician certification, original packaging" -->

Retail customers are entitled to a 1-for-1 identical product replacement within 30 calendar days from the validated date of delivery if the product exhibits functional manufacturing defects certified by a VoxCom or authorized brand technician. If the same model is out of stock, you can return the defective product for a full refund. The item must be accompanied by the original manufacturer packaging carton, protective styrofoam, bundled accessories, and matching serial number.

### Clause 4.2 — Return Freight and Change-of-Mind Returns
<!-- policy id=POL-RET-002 category=RETURNS products=ALL brands=ALL conditions="defect, incorrect SKU or change of mind within 15 days" -->

If a return is initiated due to verified manufacturer defect or delivery of an incorrect SKU, VoxCom assumes 100% of reverse logistics collection costs. A change-of-mind return of a non-defective item is accepted within 15 days of delivery if the item has not been installed or activated and comes back complete with its box, accessories and gifts. The fee is 10% of the invoice price if the factory seal is intact, or 20% if the box was opened but the item is unused and unscratched. For a change-of-mind return, you pay the collection fee at the delivery rates in Clause 1.1 or bring the item to a VoxCom warehouse. An item that has been installed or used, or is more than 15 days past delivery, is not accepted as a change-of-mind return.

### Clause 4.3 — How Exchange, Return and Refund Requests Are Handled
<!-- policy id=POL-RET-003 category=RETURNS products=ALL brands=ALL conditions="request recorded; VoxCom decides eligibility" -->

Under the VoxCom return policy, you can ask VoxCare to record a request for an exchange, a return and refund, or a repair under warranty. Before anything is sent, VoxCare reads the request back and asks you to confirm it. VoxCom then rechecks eligibility; a return ticket (RMA) is opened only after a VoxCom or authorized brand technician has certified the defect. VoxCom, not the voice assistant, decides whether a request is approved and carries out collection, replacement and any refund. Once cancellation or a return is processed, your refund goes back to your original payment method within the times in Clause 4.4.

### Clause 4.4 — Refund Timing by Payment Method
<!-- policy id=POL-RET-004 category=RETURNS products=ALL brands=ALL conditions="reference times; the bank or card issuer sets the actual time" -->

VoxCom issues a refund within 3 working days after an order is cancelled or a returned item reaches the warehouse, always to the original payment method. As a guide, the money then reaches you in 3 to 7 working days for VNPAY QR, 5 to 10 working days for domestic ATM cards and 7 to 15 working days for international cards, where it may appear on the next statement. For a cash on delivery order, VoxCom transfers the money within 3 to 5 working days after you give a bank account in the orderer's name. These are reference times; the actual time is set by your bank or card issuer. Delivery and carrying fees are refunded when VoxCom or the carrier is at fault, and a used voucher is reissued only when VoxCom is at fault.

### Clause 4.5 — Faults From Month 2 to Month 12: Exchange and Return Fees
<!-- policy id=POL-RET-005 category=RETURNS products=ALL brands=ALL conditions="months 2 to 12 after delivery; fee as a percentage of the invoice price" -->

From the second to the twelfth month after delivery, a product with a manufacturing fault is repaired under warranty by default, with the commitment in Clause 3.5. If you want a new unit instead of a repair, the fee is 10% of the invoice price for each month counted from month 2: 10% in month 2, 20% in month 3, up to 50%. A return with refund costs that fee plus 10%, up to 60%. If VoxCom broke the repair commitment in Clause 3.5, you pay half of these fees. For example, a 10,000,000 VND washing machine develops a motor fault in month 4 and you choose a new unit: the fee is 30%, which is 3,000,000 VND; if the earlier repair took more than 15 days, it is 15%, which is 1,500,000 VND. Change-of-mind returns are not accepted after day 15, and from month 13 the brand warranty applies.

### Clause 4.6 — Missing Accessories and Gifts
<!-- policy id=POL-RET-006 category=RETURNS products=ALL brands=ALL conditions="missing accessories or gifts; excluded item types" -->

If bundled accessories are missing from a defective product, the exchange still goes ahead: each missing accessory is charged at the genuine accessory price, up to 5% of the invoice price in total, while the original carton and a matching serial number remain required. Gifts bundled with the product come back with it; a lost or used gift is deducted at its listed price. Made-to-order items, opened consumables such as filters and batteries, and redeemed software codes cannot be exchanged.

### Clause 4.7 — Showroom Display Units
<!-- policy id=POL-RET-007 category=RETURNS products=ALL brands=ALL conditions="item sold as a display unit" -->

A showroom display unit is labelled as a display unit on the product page and the invoice. A technical fault within 30 days of delivery gets a like-for-like display unit when one is available, or a full refund; there is no change-of-mind return for display units, and the remaining brand warranty applies after 30 days.

## 5. Orders

### Clause 5.1 — Placing an Order
<!-- policy id=POL-ORD-001 category=ORDERS products=ALL brands=ALL conditions="orders are placed on the storefront or by staff" -->

Orders are placed on the VoxCom web storefront or by VoxCom sales staff. The VoxCare voice assistant gives product advice before you buy but does not place orders or take payment. If you want to buy, VoxCare records your request, with the product and any voucher you named, and a VoxCom sales specialist contacts you by phone or SMS during business hours to complete the order. Payment methods include cash on delivery for orders up to 20,000,000 VND (larger orders are paid online), VNPAY QR, domestic ATM cards and international Visa, Mastercard and JCB cards. A prepaid order left unpaid for 24 hours is cancelled automatically, and you are told by SMS. On the storefront you can check out with an account or as a guest: a guest order is kept under the recipient's phone number, is tracked with the order code and that phone number, and appears in the account if you later register with the same number. At checkout you may choose a preferred delivery day within the next 7 days and a time slot of 08:00 to 11:00, 13:00 to 16:00 or 17:00 to 20:00; VoxCom calls to confirm before delivery, and the day may move if the item must come from another warehouse. Deliveries beyond 30 km take no slot. A company VAT invoice needs the company name, its 10 or 13 digit tax code, its registered address and an email address; electronic invoices are sent by email after delivery.

### Clause 5.2 — Prices, Stock and Vouchers
<!-- policy id=POL-ORD-002 category=ORDERS products=ALL brands=ALL conditions="values as stored at the time of the call; voucher conditions per code" -->

Prices and stock are given as recorded in VoxCom's system at the time of your call. Stock is quoted for the products you ask about; counts for a whole category are not given by phone, and you can browse every model on the VoxCom web storefront. Each voucher code has its own conditions: the product category, a minimum order value, a maximum discount and a validity period. A code that has expired or been retired is no longer valid. Quoting a voucher does not reserve the discount; it is applied when the order is placed. One voucher applies per order, a voucher cannot be exchanged for money, and an exchange order keeps the discounts of the original order.

### Clause 5.3 — Cancelling an Order
<!-- policy id=POL-ORD-003 category=ORDERS products=ALL brands=ALL conditions="order status at the time of the request" -->

An order can be cancelled while it is awaiting confirmation, confirmed or being processed. Before the cancellation is sent, VoxCare tells you the order total and any fee and asks you to confirm. Once an order has been handed to the carrier or is out for delivery, it can no longer be cancelled, and VoxCom does not record a cancellation request for it. You can still refuse the delivery when the driver calls: a cash on delivery order then costs nothing, and a prepaid order is refunded in full once the item is back at the warehouse and inspected intact, minus the regional freight fee for a delivery beyond 30 km if one was charged. Once it is delivered, you can ask for a return under Clause 4. Refund times follow Clause 4.4.

### Clause 5.4 — Changing the Delivery Date or Address
<!-- policy id=POL-ORD-004 category=ORDERS products=ALL brands=ALL conditions="order status and confirmation; VoxCom executes" -->

You can ask to move a delivery to another day or to change the delivery address of your own order. VoxCare first tells you exactly what will change and asks you to confirm; some changes need a second confirmation. VoxCom rechecks the order when the request arrives, because its status may have changed, and confirms the result; until then nothing has changed. A request that has not been sent yet can be withdrawn at no cost. A change that has already been carried out is not undone automatically: undoing it is a new request that VoxCom may or may not be able to accept.

## 6. Customer Support and Privacy

### Clause 6.1 — Caller Verification and Whose Orders Can Be Discussed
<!-- policy id=POL-SUP-001 category=SUPPORT products=ALL brands=ALL conditions="caller verification before order details; one-time code for sensitive actions" -->

Order details are shared only with the customer the order belongs to. VoxCare verifies you with the phone number used at checkout before it reads any order, and it shares details only for orders on your verified account. A phone number, an order code or a voice alone is not proof of identity for sensitive actions: in production, VoxCom sends a 6-digit one-time code by SMS to the ordering phone number before reading your order history, changing a delivery address, or cancelling an order from another number. The code is valid for 5 minutes and is locked for 15 minutes after 3 wrong attempts; VoxCare never reads it aloud, and transcripts mask it. This demo simulates that step. Requests about another person's order, even a family member's, are declined and logged.

### Clause 6.2 — Personal Data Protection and Sharing With Carriers
<!-- policy id=POL-SUP-002 category=SUPPORT products=ALL brands=ALL conditions="personal data handling" -->

VoxCom processes your phone number, address and call content to answer your request, under Vietnam's Personal Data Protection Law 91/2025/QH15 and Decree 356/2025/ND-CP. Phone numbers, addresses and names are masked before conversation text is logged, stored or sent to speech and language service providers, and those providers may not train on customer data. Carriers receive only the order code and delivery details they need, and payment gateways receive only transaction codes, never the conversation. Data is stored in Vietnam or in a region permitted by law. Call audio is turned into text only to understand your request; the demo keeps no recordings and collects no voice biometrics, and real voices of participants are used for testing and demos only with their written consent.

### Clause 6.3 — Automated Assistant, Not a Real Person, and Human Callback
<!-- policy id=POL-SUP-003 category=SUPPORT products=ALL brands=ALL conditions="handoff recorded; no live transfer" -->

VoxCare is an automated voice assistant, not a person, and says so when the call starts. You can ask for a real person at any time. VoxCare records your request under a reference ticket, together with a summary of the conversation, so you do not have to repeat yourself, and a support specialist contacts you by phone or SMS during business hours. VoxCare also offers human support when it cannot help with a request or still cannot understand it after a few attempts.

### Clause 6.4 — Contact Channels, Hours and Languages
<!-- policy id=POL-SUP-004 category=SUPPORT products=ALL brands=ALL conditions="channel hours and call language in clause" -->

You can reach VoxCom through the VoxCare voice assistant at any time, the toll-free hotline 1800 6868 from 08:00 to 21:00 every day, and support requests on the website, which can be sent at any time and are handled by staff from 08:00 to 21:00. VoxCare greets a call from a Vietnamese number in Vietnamese and a call from a foreign or withheld number in English; your first words after the greeting set the language of the call, and VoxCare follows if you clearly switch language. VoxCare serves in Vietnamese and English; the website and support staff serve in Vietnamese.
