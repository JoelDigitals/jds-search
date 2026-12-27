package com.joeldigitals.jdsmaps

import android.content.Context
import android.net.Uri
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.File
import java.io.InputStream
import java.security.MessageDigest

/**
 * Everything the app shows comes from here instead of the website: page, scripts, letters and symbols from the app itself,
 * tiles from the phone, and "api/…" for search, routes and downloads without internet.
 */
class AppPages(private val context: Context, private val site: Uri) {
    private val store = MapStore(context)
    private val tiles = Tiles(store)
    private val folder = File(context.noBackupFilesDir, "roads")
    private val names = Names(store)
    private val router = Router(context, folder, names)
    private val downloads = Downloads(store, tiles, Segments(store, folder))
    private val shops = File(context.filesDir, "businesses.json")
    private val library = File(context.noBackupFilesDir, "library").apply { mkdirs() }

    fun close() = downloads.close()
    fun keepBusinesses(json: String) { if (json.length < 5_000_000 && json.startsWith("[")) shops.writeText(json) }

    /** Null: the WebView asks the internet. */
    fun answer(request: WebResourceRequest): WebResourceResponse? {
        val url = request.url
        if (request.method != "GET") return null
        if (url.host in LIBRARIES && url.scheme == "https" && request.requestHeaders.keys.none { it.equals("Range", true) }) return library(url.toString())
        val path = url.path.orEmpty()
        if (url.host != site.host || url.port != site.port || !path.startsWith(ROOT)) return null
        val file = path.removePrefix(ROOT)
        return try {
            when {
                file.isEmpty() -> page()
                file.startsWith("tiles/") -> { val (z, x, y) = file.removePrefix("tiles/").removeSuffix(".pbf").split("/").map { it.toInt() }; response("application/x-protobuf", ByteArrayInputStream(MapStore.unzip(tiles.get(z, x, y)))) }
                file.startsWith("fonts/") -> font(file)
                file.startsWith("api/") -> response("application/json", api(file.removePrefix("api/"), url).toString().byteInputStream())
                else -> asset(file)
            }
        } catch (e: Exception) {
            if (BuildConfig.DEBUG && file.startsWith("api/")) android.util.Log.w("JDSMaps", file, e)
            response("application/json", "{}".byteInputStream(), 503, "Unavailable")
        }
    }

    private fun api(name: String, url: Uri): JSONObject {
        fun text(key: String) = url.getQueryParameter(key).orEmpty()
        fun number(key: String) = text(key).toDouble()
        fun box() = text("box").split(",").map { it.toDouble() }.let { Box(it[0], it[1], it[2], it[3]) }
        when (name) {
            "areas" -> return downloads.list()
            "download" -> downloads.start(text("name"), box())
            "resume" -> downloads.resume(text("id").toLong())
            "pause" -> downloads.pause(text("id").toLong())
            "delete" -> downloads.delete(text("id").toLong())
            "search" -> return names.search(text("q"), number("lat"), number("lng"), text("limit").toInt())
            "nearby" -> return names.nearby(text("kinds").split(","), box())
            "reverse" -> return names.reverse(number("lat"), number("lng"))
            "route" -> return router.route(text("points").split(";").map { p -> p.split(",").map { it.toDouble() }.toDoubleArray() }, text("mode"), text("avoid").split(",").toSet(), text("alternatives") == "1")
            else -> throw IllegalArgumentException(name)
        }
        return JSONObject()
    }

    private fun read(file: String) = context.assets.open("app/$file").use { it.readBytes() }

    private fun page(): WebResourceResponse {
        val known = if (shops.exists()) shops.readText().replace("<", "\\u003c") else "[]"
        val html = String(read("index.html")).replace("<!--icons-->", String(read("icons.html"))).replace("<!--bar-->", String(read("maps-bar.html")))
            .replace("<!--body-->", String(read("maps-body.html"))).replace("/*businesses*/", known)
        return response("text/html", html.byteInputStream())
    }

    private fun asset(file: String): WebResourceResponse = response(
        when (file.substringAfterLast('.')) { "js" -> "text/javascript"; "css" -> "text/css"; "json" -> "application/json"; "png" -> "image/png"; else -> "application/octet-stream" },
        context.assets.open("app/$file")
    )

    /** Common letters are part of the app, rare ones are fetched once. Without them the map still draws the rest. */
    private fun font(file: String): WebResourceResponse {
        val data = try { read(file) } catch (e: java.io.IOException) {
            try { kept("https://tiles.openfreemap.org/" + Uri.encode(file, "/")).first } catch (e: java.io.IOException) { ByteArray(0) }
        }
        return response("application/x-protobuf", ByteArrayInputStream(data))
    }

    /** Files of the natural voice: fixed versions, so one copy is enough and the voice works without internet. */
    private fun library(url: String): WebResourceResponse? = try { kept(url).let { (data, type) -> response(type, ByteArrayInputStream(data)) } } catch (e: java.io.IOException) { null }

    private fun kept(url: String): Pair<ByteArray, String> {
        val key = MessageDigest.getInstance("SHA-256").digest(url.toByteArray()).joinToString("") { "%02x".format(it) }
        val file = File(library, key); val type = File(library, "$key.type")
        if (file.exists() && type.exists()) return file.readBytes() to type.readText()
        val answer = Net.get(url)
        if (answer.code != 200) throw java.io.IOException("library ${answer.code}")
        val fresh = File.createTempFile("load", null, library); fresh.writeBytes(answer.data); fresh.renameTo(file)
        type.writeText(answer.type.substringBefore(";"))
        return answer.data to answer.type.substringBefore(";")
    }

    private fun response(type: String, data: InputStream, code: Int = 200, reason: String = "OK") =
        WebResourceResponse(type, if (type.startsWith("text/") || type == "application/json") "utf-8" else null, code, reason, mapOf("Access-Control-Allow-Origin" to "*", "Cache-Control" to "no-store"), data)

    companion object {
        const val ROOT = "/app/"
        private val LIBRARIES = setOf("cdn.jsdelivr.net", "cdnjs.cloudflare.com")
    }
}
