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
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.webkit.GeolocationPermissions
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout

/** JDS Maps as an app of its own: the page, the map and the routes come from the phone (AppPages), voice and position from Android. */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var pages: AppPages
    private lateinit var speaker: Speaker
    private var home = "https://jds-search.de/app/"
    private var askLocation: (() -> Unit)? = null
    @Volatile private var navigating = false

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (BuildConfig.DEBUG) intent.getStringExtra("home")?.let { home = it }
        speaker = Speaker(this)
        pages = AppPages(applicationContext, Uri.parse(home))
        web = WebView(this).apply {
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
        val root = FrameLayout(this)
        root.addView(web)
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
        speaker.close(); web.destroy(); pages.close()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = back()

    /** Maps closes its own panels first. */
    private fun back() = web.evaluateJavascript("!!(window.jdsBack && jdsBack())") { handled ->
        if (handled != "true") moveTaskToBack(true)
    }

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
        val ground = getColor(R.color.ground)
        web.setBackgroundColor(ground)
        (web.parent as? View)?.setBackgroundColor(ground)
        val dark = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
        if (Build.VERSION.SDK_INT >= 30) {
            val light = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
            window.insetsController?.setSystemBarsAppearance(if (dark) 0 else light, light)
        }
    }

    private inner class Pages : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? = pages.answer(request)

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url; val own = Uri.parse(home)
            // Only the map itself opens here; everything else goes to the browser and never reaches the bridge.
            if (url.scheme == own.scheme && url.authority == own.authority && url.path == own.path) return false
            if (url.scheme !in listOf("https", "http", "tel", "mailto", "geo")) return true
            try { startActivity(Intent(if (url.scheme == "tel") Intent.ACTION_DIAL else Intent.ACTION_VIEW, url)) } catch (e: ActivityNotFoundException) { /* no app for it */ }
            return true
        }
        override fun onPageStarted(view: WebView, url: String?, icon: Bitmap?) = bridgeNavigation(false)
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
        @JavascriptInterface fun keep(businesses: String) = pages.keepBusinesses(businesses)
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
