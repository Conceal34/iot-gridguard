# GridGuard Known Limitations & Future Scope

## Known Limitations
1. **Experimental ML baseline:** `iforest-exp-v1` was trained on 7 normal hardware samples (`experimental=True`). Accumulate >= 300 normal samples from live telemetry and retrain via `ml/training/train_isolation_forest.py` before relying on Isolation Forest scores.
2. **No labeled fault classifier yet:** `RandomForestClassifier` (`train_random_forest.py`) remains un-trained until sufficient real labeled events (`>= 5` samples per class across >= 2 classes) are confirmed.
3. **Android notifications:** `@capacitor/local-notifications` delivers system notifications while the app is open/polling; background push notifications when the app is force-killed require adding Firebase Cloud Messaging (`google-services.json` + backend FCM sender).
4. **Safety & certification:** Software anomaly detection is informational only and must **not** be presented or wired as a certified electrical protection / breaker mechanism.
5. **ESP32 2.4 GHz constraint:** ESP32 only supports 2.4 GHz Wi-Fi; mobile hotspots must be set to 2.4 GHz compatibility mode.

## Future Scope
- Retrain Isolation Forest and Random Forest models periodically from PostgreSQL exports.
- Migrate PostgreSQL to Amazon RDS and container hosting to ECS/Fargate if multi-node scale requires it.
- Add Firebase Cloud Messaging (FCM) for background push alerts on Android when app is closed.
- Add MQTT broker ingestion alongside HTTPS REST batches for multi-room sensor fleets.
- Move personal Wi-Fi credentials out of `.ino` into an untracked `secrets.h` header before publishing to a public repository.
