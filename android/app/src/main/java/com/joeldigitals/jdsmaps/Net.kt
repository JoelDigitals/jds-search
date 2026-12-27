package com.joeldigitals.jdsmaps

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.zip.GZIPOutputStream

class Answer(val code: Int, val data: ByteArray, val type: String, val zipped: Boolean, val etag: String, val range: String)

object Net {
    /** The map servers ask for a name that tells the app. */
    private val AGENT = "JDSMaps/${BuildConfig.VERSION_NAME} (Android)"

    fun get(url: String, range: LongRange? = null, zip: Boolean = false): Answer {
        val line = URL(url).openConnection() as HttpURLConnection
        line.connectTimeout = 8000; line.readTimeout = 25000
        line.setRequestProperty("User-Agent", AGENT)
        line.setRequestProperty("Accept-Encoding", if (zip) "gzip" else "identity")
        if (range != null) line.setRequestProperty("Range", "bytes=${range.first}-${range.last}")
        val code = line.responseCode
        if (code !in 200..299) { line.errorStream?.use { it.readBytes() }; return Answer(code, ByteArray(0), "", false, "", "") }
        val data = line.inputStream.use { it.readBytes() }
        return Answer(code, data, line.contentType ?: "", line.contentEncoding == "gzip", line.getHeaderField("ETag") ?: "", line.getHeaderField("Content-Range") ?: "")
    }

    fun gzip(data: ByteArray): ByteArray = ByteArrayOutputStream().also { out -> GZIPOutputStream(out).use { it.write(data) } }.toByteArray()
}

/** Vector tiles of OpenFreeMap: from the phone if they are there, otherwise from the internet and then kept for a while. */
class Tiles(private val store: MapStore) {
    @Volatile private var pattern: String? = null

    @Synchronized private fun pattern(fresh: Boolean): String {
        pattern?.takeIf { !fresh }?.let { return it }
        val known = store.meta("tiles"); val at = store.meta("tiles_at")?.toLongOrNull() ?: 0
        if (!fresh && known != null && System.currentTimeMillis() - at < 86400000) { pattern = known; return known }
        val found = try { org.json.JSONObject(String(Net.get("https://tiles.openfreemap.org/planet").data)).getJSONArray("tiles").getString(0) } catch (e: Exception) { known ?: throw IOException("tiles", e) }
        store.meta("tiles", found); store.meta("tiles_at", System.currentTimeMillis().toString()); pattern = found
        return found
    }

    /** Compressed tile from the internet; an empty one where there is nothing. */
    fun load(z: Int, x: Int, y: Int): ByteArray {
        for (fresh in listOf(false, true)) {
            val answer = Net.get(pattern(fresh).replace("{z}", "$z").replace("{x}", "$x").replace("{y}", "$y"), zip = true)
            if (answer.code == 204) return Net.gzip(ByteArray(0))
            if (answer.code in 200..299) return if (answer.zipped) answer.data else Net.gzip(answer.data)
            if (answer.code !in listOf(403, 404, 410)) throw IOException("tile ${answer.code}")  // otherwise the tiles have moved
        }
        throw IOException("tile")
    }

    fun get(z: Int, x: Int, y: Int): ByteArray = store.tile(z, x, y) ?: load(z, x, y).also { store.cache(z, x, y, it) }
}
