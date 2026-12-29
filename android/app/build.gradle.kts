plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }
android {
    namespace = "kr.co.localhub.work"
    compileSdk = 34
    defaultConfig {
        applicationId = "kr.co.localhub.work"
        minSdk = 26
        targetSdk = 34
        versionCode = (System.getenv("VERSION_CODE") ?: "1").toInt()
        versionName = System.getenv("VERSION_NAME") ?: "1.0.0"
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            // 사내 배포용: 빌드 서버의 임시 키로 서명합니다 (새 버전은 기존 앱 삭제 후 설치)
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
}
dependencies { }
