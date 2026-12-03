# UPAY BICARES V12.8.3 — Public Website Details Update

## Included
- Public landing page reorganized into a cleaner welcome section, About, loan information/pricing, and contact/business details.
- Published contact email: upaybicares@gmail.com
- Published contact phone: +91 91501 94869 (click-to-call enabled)
- Published postal address transcribed from the supplied TAN allotment letter: 53/1, Vasanth Nagar Road, Singanallur, Coimbatore South, Coimbatore – 641005, Tamil Nadu, India.
- Footer now repeats the business email, phone and contact-page anchor across the site.
- Loan product cards show configured product names, amount ranges and frequency; the page states that final interest, fees, installment count and total payable must be disclosed in the written offer before acceptance.

## Important business identity check
The supplied TAN allotment letter names **BICARES TECH PRIVATE LIMITED**. The application branding currently says **UPAY BICARES**. Before PhonePe merchant verification, ensure the legal merchant name, PAN/TAN, bank account holder, website legal disclosures and PhonePe application all refer to the same legal entity/authorized trade name. Do not change the legal entity name based only on branding.

## PhonePe gateway status
This release does NOT claim to contain a live PhonePe gateway. The existing codebase uses a Merchant UPI QR/manual verification flow and explicitly has no PhonePe PG integration. A real PhonePe Standard Checkout integration requires the merchant's PhonePe-issued Client ID, Client Secret and Client Version, the production environment enabled by PhonePe, and webhook configuration/verification. Do not paste secrets into source code, chat, or a public repository; configure them as server environment secrets. Payment must remain pending until a server-side status check or authenticated webhook confirms success.

Official developer resources: https://developer.phonepe.com/ and PhonePe's Python SDK: https://github.com/PhonePe/phonepe-pg-sdk-python

## Verification limitations
These website changes address the three website-content rejection reasons reported by the user, but do not guarantee KYC or merchant approval. PhonePe may also require legal entity details, privacy policy, terms, refund/cancellation policy, loan/financial-services compliance information, bank proof and other documents. Confirm that the address printed above is the current business postal/registered address accepted by the merchant application.
