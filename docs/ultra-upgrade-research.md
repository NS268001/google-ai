# Ultra upgrade archive research (not implemented)

The 7z includes `ultra_prorate.py`, an inspection stage and a paid upgrade stage for existing Pro subscriptions. It reads private Google Play subscription records and uses purchase tokens with an unofficial billing bridge. The Universal ZIP includes `race_oneshot.py` and automates trial enrollment, subscription monitoring and paid replacement while a refund may be pending.

These are not equivalent to opening Google One or entering dates manually. Their eligibility, conversion estimates, charges and activation claims have not been verified. No new upgrade execution path is shipped. The earlier manual-entry prototype and its packaging changes have been withdrawn; the existing Pro, Ultra one-shot and legacy flow are preserved.

A supported implementation requires an authorized subscription source and an official plan-change interface. It must stop on ineligibility, show actual charges and let the user confirm in Google Play. This document is research only.
