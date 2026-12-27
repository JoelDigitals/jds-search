package com.joeldigitals.jdsmaps

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.Callable
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Downloads areas one after the other. Limits of OpenFreeMap: 3,000 tiles and 50 MB each, four at a time. */
class Downloads(private val store: MapStore, private val tiles: Tiles, private val segments: Segments) {
    private val queue = Executors.newSingleThreadExecutor()
    private val lines = Executors.newFixedThreadPool(4)
    @Volatile private var closed = false

    init {
        // What was running when the app was closed waits for a tap.
        for (area in store.areas()) if (area.state == "loading" || area.state == "waiting") store.setArea(area.id, "state" to "paused")
        queue.execute { store.tidy() }
    }

    fun close() { closed = true; queue.shutdown(); lines.shutdownNow() }

    fun list() = JSONObject().put("areas", JSONArray(store.areas().map { a ->
        JSONObject().put("id", a.id).put("name", a.name).put("box", JSONArray(listOf(a.box.south, a.box.west, a.box.north, a.box.east))).put("state", a.state)
            .put("progress", if (a.total > 0) a.done.toDouble() / a.total else 0.0).put("bytes", a.bytes).put("at", a.at).put("note", a.note)
    }))

    fun start(name: String, box: Box) {
        require(box.north > box.south && box.east > box.west && (0..14).sumOf { box.columns(it).count() * box.rows(it).count() } <= TILES) { "box" }
        val id = store.addArea(name.take(80), box); queue.execute { run(id) }
    }
    fun resume(id: Long) { if (store.area(id)?.state == "paused") { store.setArea(id, "state" to "waiting", "note" to ""); queue.execute { run(id) } } }
    fun pause(id: Long) = store.setArea(id, "state" to "paused")
    fun delete(id: Long) {
        val area = store.area(id) ?: return
        pause(id); queue.submit { store.deleteArea(area); segments.build() }.get(60, TimeUnit.SECONDS)
        queue.execute { try { store.writableDatabase.execSQL("VACUUM") } catch (e: Exception) { /* somebody is reading */ } }
    }

    private fun running(id: Long) = !closed && store.area(id)?.state == "loading"

    private fun run(id: Long) {
        val area = store.area(id) ?: return
        if (area.state != "waiting") return
        val box = area.box; val midX = Grid.x((box.west + box.east) / 2, 14); val midY = Grid.y((box.south + box.north) / 2, 14)
        // Overview first, then the details from the middle to the edge.
        val wanted = (0..13).flatMap { z -> box.columns(z).flatMap { x -> box.rows(z).map { y -> Triple(z, x, y) } } } +
            box.columns(14).flatMap { x -> box.rows(14).map { y -> Triple(14, x, y) } }.sortedBy { (_, x, y) -> maxOf(kotlin.math.abs(x + .5 - midX), kotlin.math.abs(y + .5 - midY)) }
        store.setArea(id, "state" to "loading", "total" to wanted.size + ROADS, "done" to 0, "bytes" to 0L)
        try {
            // Roads first: they are small and needed for every route.
            var bytes = segments.load(box) { running(id) }; var done = ROADS; var note = ""
            for (group in wanted.chunked(16)) {
                if (!running(id)) return
                bytes += group.map { (z, x, y) -> lines.submit(Callable { one(z, x, y) }) }.sumOf { try { it.get() } catch (e: ExecutionException) { throw e.cause ?: e } }
                done += group.size; store.setArea(id, "done" to done, "bytes" to bytes)
                if (bytes > BYTES) { note = "Dicht bebaut: Am Rand fehlen Straßendetails."; break }
            }
            segments.build()
            if (running(id)) store.setArea(id, "state" to "done", "done" to wanted.size + ROADS, "bytes" to bytes, "at" to System.currentTimeMillis(), "note" to note)
        } catch (e: Exception) {
            if (running(id)) store.setArea(id, "state" to "paused", "note" to "Die Verbindung ist abgebrochen.")
        }
    }

    private fun one(z: Int, x: Int, y: Int): Long {
        val known = store.tile(z, x, y)
        if (known != null && store.isKept(z, x, y)) return known.size.toLong()
        var data = known
        for (attempt in 1..3) {
            if (data != null) break
            try { data = tiles.load(z, x, y) } catch (e: IOException) { if (attempt == 3) throw e; Thread.sleep(800L * attempt) }
        }
        store.keep(z, x, y, data!!)
        return data.size.toLong()
    }

    private companion object { const val TILES = 3000; const val BYTES = 49L shl 20; const val ROADS = 20 }
}
