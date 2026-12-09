FROM eclipse-temurin:17-jdk AS android-builder

ARG CMDLINE_TOOLS_URL="https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip"
ENV ANDROID_HOME=/opt/android-sdk \
    ANDROID_SDK_ROOT=/opt/android-sdk \
    PATH="/opt/android-sdk/cmdline-tools/latest/bin:/opt/android-sdk/platform-tools:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p "${ANDROID_HOME}/cmdline-tools" \
    && curl -fsSL "${CMDLINE_TOOLS_URL}" -o /tmp/cmdline-tools.zip \
    && unzip -q /tmp/cmdline-tools.zip -d "${ANDROID_HOME}/cmdline-tools" \
    && mv "${ANDROID_HOME}/cmdline-tools/cmdline-tools" "${ANDROID_HOME}/cmdline-tools/latest" \
    && rm -f /tmp/cmdline-tools.zip \
    && yes | sdkmanager --licenses >/dev/null \
    && sdkmanager "platform-tools" "platforms;android-34" "build-tools;34.0.0"

WORKDIR /workspace/frontend
COPY frontend/node_modules/@capacitor/android /workspace/frontend/node_modules/@capacitor/android
COPY frontend/node_modules/@capacitor/local-notifications /workspace/frontend/node_modules/@capacitor/local-notifications
COPY frontend/android /workspace/frontend/android

WORKDIR /workspace/frontend/android
RUN chmod +x ./gradlew \
    && ./gradlew assembleDebug --no-daemon

FROM scratch AS artifact
COPY --from=android-builder /workspace/frontend/android/app/build/outputs/apk/debug/app-debug.apk /gridguard-debug.apk
