# GridGuard Known Limitations & Future Scope

## Known Limitations
1. **Multi-regime Isolation Forest coverage:** `iforest-live-v3` was trained with `--balance-regimes` across idle (`< 2 W`), laptop charger (`10–29 W`), and iron (`~945 W`) real sessions (`0.00%` false positives on `602` unseen holdout samples across all three regimes), though transient `0 -> 949 W` turn-on steps briefly flag `unclassified_ml_anomaly` for ~6 seconds (`w10s_power_roc` / `w10s_power_std`) and intermediate inductive loads (e.g., 50–300 W motors) have not yet been captured.
2. **No labeled fault classifier yet:** `RandomForestClassifier` (`train_random_forest.py`) remains un-trained (`0` verified fault labels exist). Collect controlled labelled sessions across `>= 2` classes (`>= 5` samples/class) via `ml/training/collect_labeled_session.py` before running `train-rf`.
3. **ESP32 TLS pinning & `MODE:USB`:** `iot-gridguard-arduino.ino` uses `secureClient.setInsecure()` for `https://` endpoints and does not parse `MODE:USB\n` serial commands (backend deduplication prevents duplicate DB rows if Mode A and Mode B overlap).
4. **HTTPS pending domain on EC2:** Current EC2 deployment (`3.25.203.129`) serves HTTP only because bare IPs cannot obtain Let's Encrypt certificates without a domain name.
5. **Android notifications:** `@capacitor/local-notifications` delivers system notifications while the app is open/polling; background push notifications when the app is force-killed require Firebase Cloud Messaging (`google-services.json` + backend FCM sender).
6. **Safety & certification:** Software anomaly detection is informational only and must **not** be presented or wired as a certified electrical protection / breaker mechanism.
7. **ESP32 2.4 GHz constraint:** ESP32 only supports 2.4 GHz Wi-Fi; mobile hotspots must be set to 2.4 GHz compatibility mode.

## Future Scope
- Capture active appliance sessions (`100 W`, `500 W`, `1500 W`) and retrain `iforest-live-v3` + supervised `RandomForestClassifier`.
- Provision domain DNS + Let's Encrypt HTTPS on AWS EC2 and pin root CA in ESP32 firmware.
- Migrate PostgreSQL to Amazon RDS and add Firebase Cloud Messaging (FCM) for background Android push alerts.
- Add MQTT broker ingestion alongside HTTPS REST batches for multi-node sensor fleets.
