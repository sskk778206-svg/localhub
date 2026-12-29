package kr.co.localhub.work

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.webkit.CookieManager
import android.webkit.GeolocationPermissions
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient

/**
 * 로컬허브 워크 앱: work.localhub.co.kr 화면을 그대로 띄우고,
 * 화면이 꺼져도 근무 중 위치를 보내는 LocationService 를 화면(JS)에서 켜고 끕니다.
 */
class MainActivity : Activity() {
    companion object { const val BASE = "https://work.localhub.co.kr" }

    private lateinit var web: WebView
    private var fileCallback: ValueCallback<Array<Uri>>? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this)
        setContentView(web)
        CookieManager.getInstance().setAcceptCookie(true)
        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            setGeolocationEnabled(true)
            mediaPlaybackRequiresUserGesture = false
            userAgentString = "$userAgentString LocalhubWorkApp/1"
        }
        web.addJavascriptInterface(Bridge(), "LHWNative")
        web.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
                val u = req.url
                if (u.host == Uri.parse(BASE).host) return false
                startActivity(Intent(Intent.ACTION_VIEW, u)) // 다른 사이트(카카오맵 링크 등)는 브라우저로
                return true
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) {
                callback.invoke(origin, origin.startsWith(BASE), false)
            }
            override fun onShowFileChooser(v: WebView, cb: ValueCallback<Array<Uri>>, p: FileChooserParams): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = cb
                return try { startActivityForResult(p.createIntent(), 77); true } catch (e: Exception) { fileCallback = null; false }
            }
        }
        askPermissions()
        val open = intent?.getStringExtra("room")
        web.loadUrl(BASE + "/")
        if (open != null) web.postDelayed({ web.evaluateJavascript("window.LHW&&LHW.openRoom($open)", null) }, 2500)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra("room")?.let { web.evaluateJavascript("window.LHW&&LHW.openRoom($it)", null) }
    }

    override fun onResume() { super.onResume(); web.evaluateJavascript("window.LHW&&LHW.refresh()", null) }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == 77) {
            fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            fileCallback = null
        } else super.onActivityResult(requestCode, resultCode, data)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() { if (web.canGoBack()) web.goBack() else super.onBackPressed() }

    private fun askPermissions() {
        val need = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            need += Manifest.permission.ACCESS_FINE_LOCATION; need += Manifest.permission.ACCESS_COARSE_LOCATION
        }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            need += Manifest.permission.POST_NOTIFICATIONS
        if (need.isNotEmpty()) requestPermissions(need.toTypedArray(), 1)
    }

    inner class Bridge {
        @JavascriptInterface fun setToken(t: String) {
            getSharedPreferences("lhw", MODE_PRIVATE).edit().putString("token", t).apply()
            if (t.isEmpty()) stopService(Intent(this@MainActivity, LocationService::class.java))
        }
        @JavascriptInterface fun startTracking(intervalSec: Int) {
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                runOnUiThread { askPermissions() }; return
            }
            val i = Intent(this@MainActivity, LocationService::class.java).putExtra("interval", intervalSec.coerceIn(30, 1800))
            runOnUiThread { startForegroundService(i) }
        }
        @JavascriptInterface fun stopTracking() { runOnUiThread { stopService(Intent(this@MainActivity, LocationService::class.java)) } }
        @JavascriptInterface fun requestPermissions() { runOnUiThread { askPermissions() } }
    }
}
