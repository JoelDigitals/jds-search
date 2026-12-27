package com.joeldigitals.jdsmaps

import btools.util.Crc32
import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import kotlin.math.floor

/**
 * Road data of BRouter. Its files hold 5 x 5 degrees (up to 250 MB), sorted into cells of a few kilometres.
 * Only the cells of the downloaded areas are fetched, and written into small files of the same format.
 */
class Segments(private val store: MapStore, private val folder: File) {
    private class Source(val index: LongArray, val version: Int, val divisor: Int, val height: Int, val etag: String)

    private fun name(lon: Int, lat: Int): String {
        val west = lon - lon % 5 - 180; val south = lat - lat % 5 - 90
        return (if (west < 0) "W${-west}" else "E$west") + "_" + (if (south < 0) "S${-south}" else "N$south") + ".rd5"
    }
    private fun url(lon: Int, lat: Int) = "https://brouter.de/brouter/segments4/" + name(lon, lat)

    private fun source(url: String): Source? {
        val head = Net.get(url, 0L..199L)
        if (head.code == 404) return null
        if (head.code != 206) throw IOException("roads ${head.code}")
        val buffer = ByteBuffer.wrap(head.data); var version = 0
        val index = LongArray(25) { val v = buffer.long; if (it == 0) version = (v ushr 48).toInt(); v and 0xffffffffffffL }
        val tail = ByteBuffer.wrap(part(url, index[24], 113, head.etag))
        tail.long
        val divisor = when (Crc32.crc(head.data, 0, 200)) { tail.int xor 2 -> 32; else -> throw IOException("roads: unknown format") }
        return Source(index, version, divisor, tail.get(112).toInt(), head.etag)
    }

    private fun part(url: String, from: Long, size: Int, etag: String): ByteArray {
        val answer = Net.get(url, from until from + size)
        // The server replaces its files now and then; parts of two versions do not fit together.
        if (answer.code != 206 || answer.data.size != size || answer.etag != etag) throw IOException("roads ${answer.code}")
        return answer.data
    }

    /** Fetches the cells of a box. Returns the bytes. */
    fun load(box: Box, running: () -> Boolean): Long {
        var bytes = 0L; val sources = HashMap<String, Source?>()
        for (lon in floor(box.west + 180).toInt()..floor(box.east + 180).toInt()) for (lat in floor(box.south + 90).toInt()..floor(box.north + 90).toInt()) {
            val url = url(lon, lat); val source = sources.getOrPut(url) { source(url) } ?: continue
            val tile = lon % 5 * 5 + lat % 5; val div = source.divisor
            val start = if (tile > 0) source.index[tile - 1] else 200L
            if (start == source.index[tile]) continue
            val index = ByteBuffer.wrap(part(url, start, div * div * 4, source.etag)); val ends = IntArray(div * div) { index.int }
            fun end(i: Int) = if (i < 0) div * div * 4 else ends[i]
            val columns = floor((box.west + 180 - lon) * div).toInt().coerceIn(0, div - 1)..floor((box.east + 180 - lon) * div).toInt().coerceIn(0, div - 1)
            val rows = floor((box.south + 90 - lat) * div).toInt().coerceIn(0, div - 1)..floor((box.north + 90 - lat) * div).toInt().coerceIn(0, div - 1)
            for (row in rows) {
                if (!running()) return bytes
                val first = row * div + columns.first; val last = row * div + columns.last; val from = end(first - 1); val size = end(last) - from
                if (size <= 0) continue
                val data = part(url, start + from, size, source.etag); bytes += size
                store.change { db ->
                    for (sub in first..last) {
                        val a = end(sub - 1) - from; val b = end(sub) - from
                        if (b > a) db.execSQL("INSERT OR REPLACE INTO cell VALUES (?, ?, ?)", arrayOf(lon * 1000 + lat, sub, data.copyOfRange(a, b)))
                    }
                }
            }
            store.meta("roads", "${source.version},$div,${source.height}")
        }
        return bytes
    }

    /** Drops the cells no area needs and writes the files for the router. */
    @Synchronized fun build() {
        val (version, div, height) = (store.meta("roads") ?: return).split(",").map { it.toInt() }
        val boxes = store.areas().map { it.box }; val squares = sortedMapOf<Int, ArrayList<Pair<Int, Int>>>(); val stale = ArrayList<Pair<Int, Int>>()
        store.readableDatabase.rawQuery("SELECT square, sub, LENGTH(data) FROM cell ORDER BY square, sub", null).use {
            while (it.moveToNext()) {
                val square = it.getInt(0); val sub = it.getInt(1); val step = 1.0 / div
                val west = square / 1000 - 180 + sub % div * step; val south = square % 1000 - 90 + sub / div * step
                if (boxes.any { b -> west <= b.east && west + step >= b.west && south <= b.north && south + step >= b.south }) squares.getOrPut(square) { ArrayList() }.add(sub to it.getInt(2))
                else stale.add(square to sub)
            }
        }
        if (stale.isNotEmpty()) store.change { db -> for ((square, sub) in stale) db.execSQL("DELETE FROM cell WHERE square = $square AND sub = $sub") }
        folder.mkdirs()
        val files = squares.keys.groupBy { name(it / 1000, it % 1000) }
        for ((file, members) in files) {
            val order = members.associateBy { it / 1000 % 5 * 5 + it % 1000 % 5 }
            val head = ByteBuffer.allocate(200); val indexes = HashMap<Int, ByteArray>(); var at = 200L; val checks = IntArray(25)
            for (tile in 0 until 25) {
                order[tile]?.let { square ->
                    val sizes = squares.getValue(square).toMap(); var end = div * div * 4; val index = ByteBuffer.allocate(end)
                    for (sub in 0 until div * div) { end += sizes[sub] ?: 0; index.putInt(end) }
                    indexes[tile] = index.array(); checks[tile] = Crc32.crc(index.array(), 0, div * div * 4); at += end
                }
                head.putLong(version.toLong() shl 48 or at)
            }
            val fresh = File(folder, "$file.new")
            DataOutputStream(fresh.outputStream().buffered()).use { out ->
                out.write(head.array())
                for (tile in 0 until 25) {
                    val square = order[tile] ?: continue; out.write(indexes.getValue(tile))
                    for ((sub, _) in squares.getValue(square)) store.readableDatabase.rawQuery("SELECT data FROM cell WHERE square = $square AND sub = $sub", null).use { it.moveToFirst(); out.write(it.getBlob(0)) }
                }
                out.writeLong(System.currentTimeMillis()); out.writeInt(Crc32.crc(head.array(), 0, 200) xor 2)
                for (check in checks) out.writeInt(check)
                out.writeByte(height)
            }
            fresh.renameTo(File(folder, file))
        }
        folder.listFiles()?.filter { it.name !in files }?.forEach { it.delete() }
    }
}
