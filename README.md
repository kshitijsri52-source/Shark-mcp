# BTC Voice

A small personal Android app. It listens to the private alert feed of the Shark connector (`alerts.py` on `main`) and speaks it with
the phone's own voice: "Get ready, long. BTC price 48650...", "Enter long now...", "Cancelled...".
It reads alerts only. It has no access to any exchange account and cannot place orders.

**Security**
- The app opens only with the phone's own PIN or fingerprint.
- The alert key is made on the phone, kept encrypted with a key in the phone's secure hardware, never shown, never backed up.
- Every request and every answer is signed (HMAC-SHA256). A copied, old or fake message is ignored. HTTPS only.
- No outside libraries. No key or address is stored in this repository.

**Set up:** open the app, enter the server address, tap *Make a new key*, paste it in Railway → Variables as `ALERT_KEY`, tap *Start alerts*.

**Updates:** every build has its own signing key, so remove the old app before installing a new one, then use *Paste a key I already have*.
