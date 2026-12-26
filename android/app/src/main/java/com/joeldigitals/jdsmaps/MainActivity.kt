package com.joeldigitals.jdsmaps

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.GeolocationPermissions
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/** JDS Maps of the website with the things only an app can do: voice, position in the background, links from other apps. */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var offline: View
    private lateinit var speaker: Speaker
    private var home = "https://jds-search.de/search/maps/"
    private var askLocation: (() -> Unit)? = null
    private var failed = false
    @Volatile private var navigating = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (BuildConfig.DEBUG) intent.getStringExtra("home")?.let { home = it }
        speaker = Speaker(this)
        web = WebView(this).apply {
            setBackgroundColor(getColor(R.color.ground))
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.setGeolocationEnabled(true)
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            settings.userAgentString += " JDSMaps/" + BuildConfig.VERSION_NAME
            addJavascriptInterface(Bridge(), "JDSApp")
            webViewClient = Pages()
            webChromeClient = Chrome()
        }
        offline = offlineView()
        val root = FrameLayout(this)
        root.setBackgroundColor(getColor(R.color.ground))
        root.addView(web); root.addView(offline)
        root.setOnApplyWindowInsetsListener { view, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime())
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
                WindowInsets.CONSUMED
            } else view.onApplyWindowInsets(insets)
        }
        setContentView(root)
        colorBars()
        if (Build.VERSION.SDK_INT >= 33) onBackInvokedDispatcher.registerOnBackInvokedCallback(0) { back() }
        if (state == null || web.restoreState(state) == null) web.loadUrl(address(intent))
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.data != null) web.loadUrl(address(intent))
    }

    override fun onSaveInstanceState(out: Bundle) { super.onSaveInstanceState(out); web.saveState(out) }

    override fun onConfigurationChanged(config: Configuration) { super.onConfigurationChanged(config); colorBars() }

    override fun onDestroy() {
        stopService(Intent(this, NavigationService::class.java))
        speaker.close(); web.destroy()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = back()

    /** Maps closes its own panels first. */
    private fun back() = web.evaluateJavascript("!!(window.jdsBack && jdsBack())") { handled ->
        if (handled != "true") { if (web.canGoBack() && !onMaps(web.url)) web.goBack() else moveTaskToBack(true) }
    }

    private fun onMaps(url: String?) = url?.let { Uri.parse(it).path } == Uri.parse(home).path

    /** geo:48.1,11.5?q=48.1,11.5(Name), geo:0,0?q=Address and google.navigation:q=Address */
    private fun address(intent: Intent): String {
        val data = intent.data ?: return home
        val parts = data.schemeSpecificPart.orEmpty().split("?", limit = 2)
        val page = Uri.parse(home).buildUpon()
        if (data.scheme == "google.navigation") {
            val target = Regex("(?:^|&)q=([^&]*)").find(data.encodedSchemeSpecificPart.orEmpty())?.groupValues?.get(1) ?: return home
            return page.appendQueryParameter("q", "Route nach " + decode(target)).build().toString()
        }
        val query = Regex("(?:^|&)q=([^&]*)").find(data.encodedSchemeSpecificPart.orEmpty().substringAfter("?", ""))?.groupValues?.get(1)?.let(::decode).orEmpty()
        val named = Regex("^\\s*(-?[\\d.]+),\\s*(-?[\\d.]+)\\s*(?:\\((.*)\\))?\\s*$").find(query)
        val place = parts[0].substringBefore(";")
        when {
            named != null -> {
                page.appendQueryParameter("at", named.groupValues[1] + "," + named.groupValues[2])
                if (named.groupValues[3].isNotBlank()) page.appendQueryParameter("name", named.groupValues[3])
            }
            query.isNotBlank() -> page.appendQueryParameter("q", query)
            Regex("-?[\\d.]+,-?[\\d.]+").matches(place) -> page.appendQueryParameter("at", place)
        }
        return page.build().toString()
    }

    private fun decode(text: String) = Uri.decode(text.replace("+", " "))

    private fun colorBars() {
        val dark = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        if (Build.VERSION.SDK_INT >= 30) {
            val light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(if (dark) 0 else light, light)
        }
    }

    private fun offlineView(): View = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER
        setBackgroundColor(getColor(R.color.ground))
        visibility = View.GONE
        addView(TextView(context).apply {
            setText(R.string.offline); textSize = 17f; gravity = Gravity.CENTER
            setTextColor(getColor(R.color.ink)); setPadding(48, 0, 48, 48)
        })
        addView(Button(context).apply { setText(R.string.retry); setOnClickListener { web.reload() } },
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT))
    }

    private inner class Pages : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url
            // Only JDS itself stays here, so that no other page can reach the bridge.
            if (url.scheme == Uri.parse(home).scheme && url.host == Uri.parse(home).host) return false
            if (url.scheme !in listOf("https", "http", "tel", "mailto", "geo")) return true
            try { startActivity(Intent(if (url.scheme == "tel") Intent.ACTION_DIAL else Intent.ACTION_VIEW, url)) } catch (e: ActivityNotFoundException) { return true }
            return true
        }
        override fun onPageStarted(view: WebView, url: String?, icon: Bitmap?) { failed = false; bridgeNavigation(false) }
        override fun onPageFinished(view: WebView, url: String?) {
            offline.visibility = if (failed) View.VISIBLE else View.GONE
            CookieManager.getInstance().flush()
        }
        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) { failed = true; offline.visibility = View.VISIBLE }
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) {
            if (Uri.parse(origin).host != Uri.parse(home).host) { callback.invoke(origin, false, false); return }
            if (allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) { callback.invoke(origin, true, false); return }
            askLocation = { callback.invoke(origin, allowed(Manifest.permission.ACCESS_COARSE_LOCATION), false) }
            requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION), 1)
        }
    }

    override fun onRequestPermissionsResult(code: Int, permissions: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, permissions, results)
        if (code != 1) return
        askLocation?.invoke(); askLocation = null
        if (navigating) startService("", "")
    }

    private fun allowed(permission: String) = checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED

    private fun startService(title: String, text: String) {
        if (!allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) return
        val service = Intent(this, NavigationService::class.java)
        if (title.isNotEmpty()) service.putExtra("title", title).putExtra("text", text)
        try { startForegroundService(service) } catch (e: IllegalStateException) { /* not allowed from the background */ }
    }

    private fun bridgeNavigation(on: Boolean) {
        if (on == navigating) return
        navigating = on
        if (on) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            if (Build.VERSION.SDK_INT >= 33 && allowed(Manifest.permission.ACCESS_COARSE_LOCATION) && !allowed(Manifest.permission.POST_NOTIFICATIONS))
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 2)
            startService("", "")
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            stopService(Intent(this, NavigationService::class.java))
        }
    }

    /** Called by static/js/maps.js as window.JDSApp. */
    private inner class Bridge {
        @JavascriptInterface fun speak(text: String) = runOnUiThread { speaker.speak(text.take(500)) }
        @JavascriptInterface fun hush() = runOnUiThread { speaker.hush() }
        @JavascriptInterface fun duck(on: Boolean) = runOnUiThread { speaker.duck(on) }
        @JavascriptInterface fun navigation(on: Boolean) = runOnUiThread { bridgeNavigation(on) }
        @JavascriptInterface fun status(title: String, text: String) = runOnUiThread { if (navigating) startService(title.take(200), text.take(200)) }
        @JavascriptInterface fun share(title: String, link: String) = runOnUiThread {
            val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, title).putExtra(Intent.EXTRA_TEXT, link)
            startActivity(Intent.createChooser(send, title))
        }
    }
}
