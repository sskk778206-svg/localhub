package kr.co.localhub.work

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.webkit.CookieManager
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * 근무 중에만 실행되는 위치 서비스.
 * - 상단에 "근무 중 · 위치 공유 중" 알림이 항상 표시됩니다 (직원이 언제든 확인 가능).
 * - 서버가 출근 상태·근무시간이 아니라고 답하면 스스로 멈춥니다.
 * - 새 메시지·업무 알림도 같이 확인해 휴대폰 알림으로 보여줍니다.
 */
class LocationService : Service(), LocationListener {
    private val main = Handler(Looper.getMainLooper())
    private var intervalMs = 120_000L
    private var lastSent = 0L
    private var lastNotifyId = -1L
    private lateinit var lm: LocationManager

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("work", "근무 중 위치 공유", NotificationManager.IMPORTANCE_LOW))
        nm.createNotificationChannel(NotificationChannel("msg", "메시지·업무 알림", NotificationManager.IMPORTANCE_HIGH))
        lm = getSystemService(LocationManager::class.java)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        intervalMs = (intent?.getIntExtra("interval", 120) ?: 120) * 1000L
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val n = Notification.Builder(this, "work")
            .setContentTitle("근무 중 · 위치 공유 중")
            .setContentText("앱에서 [퇴근]을 누르면 위치 공유가 멈춥니다.")
            .setSmallIcon(android.R.drawable.ic_menu_mylocation)
            .setOngoing(true).setContentIntent(open).build()
        if (Build.VERSION.SDK_INT >= 29) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION) else startForeground(1, n)
        startUpdates()
        main.removeCallbacks(notifyLoop); main.post(notifyLoop)
        return START_STICKY
    }

    private fun startUpdates() {
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) { stopSelf(); return }
        lm.removeUpdates(this)
        for (p in listOf(LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER)) {
            if (lm.isProviderEnabled(p)) lm.requestLocationUpdates(p, intervalMs, 30f, this, Looper.getMainLooper())
        }
    }

    override fun onLocationChanged(loc: Location) {
        val now = System.currentTimeMillis()
        if (now - lastSent < intervalMs * 0.8) return
        lastSent = now
        val body = JSONObject().put("lat", loc.latitude).put("lng", loc.longitude).put("acc", loc.accuracy.toDouble()).put("source", "android")
        thread {
            val r = call("/api/loc", body.toString())
            if (r != null && r.optBoolean("stop", false)) main.post { stopSelf() }
        }
    }

    private val notifyLoop = object : Runnable {
        override fun run() {
            thread { checkNotify() }
            main.postDelayed(this, 60_000)
        }
    }

    private fun checkNotify() {
        val r = call("/api/notify?after=${maxOf(lastNotifyId, 0)}", null) ?: return
        if (r.has("working") && !r.optBoolean("working")) { main.post { stopSelf() }; return }
        val items = r.optJSONArray("items") ?: return
        var maxId = lastNotifyId
        for (i in 0 until items.length()) {
            val it = items.getJSONObject(i)
            val id = it.optLong("id")
            if (id > maxId) maxId = id
            if (lastNotifyId >= 0 && it.optInt("read") == 0) show(id, it.optString("text"), it.optString("link"))
        }
        lastNotifyId = maxOf(maxId, 0)
    }

    private fun show(id: Long, text: String, link: String) {
        val i = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP)
        if (link.startsWith("room:")) i.putExtra("room", link.removePrefix("room:"))
        val pi = PendingIntent.getActivity(this, id.toInt(), i, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, "msg").setContentTitle("로컬허브 워크").setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setSmallIcon(android.R.drawable.stat_notify_chat).setAutoCancel(true).setContentIntent(pi).build()
        getSystemService(NotificationManager::class.java).notify(1000 + (id % 100000).toInt(), n)
    }

    private fun call(path: String, json: String?): JSONObject? = try {
        val token = getSharedPreferences("lhw", MODE_PRIVATE).getString("token", "") ?: ""
        val cookie = CookieManager.getInstance().getCookie(MainActivity.BASE) ?: ""
        val c = URL(MainActivity.BASE + path).openConnection() as HttpURLConnection
        c.connectTimeout = 15000; c.readTimeout = 15000
        if (token.isNotEmpty()) c.setRequestProperty("x-lhw-token", token)
        if (cookie.isNotEmpty()) c.setRequestProperty("Cookie", cookie)
        if (json != null) {
            c.requestMethod = "POST"; c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.outputStream.use { it.write(json.toByteArray()) }
        }
        val code = c.responseCode
        val text = (if (code < 400) c.inputStream else c.errorStream)?.bufferedReader()?.readText() ?: "{}"
        if (code == 401) main.post { stopSelf() }
        JSONObject(text)
    } catch (e: Exception) { null }

    override fun onDestroy() {
        lm.removeUpdates(this)
        main.removeCallbacks(notifyLoop)
        super.onDestroy()
    }
}
