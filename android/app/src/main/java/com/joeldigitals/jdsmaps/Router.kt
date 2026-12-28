package com.joeldigitals.jdsmaps

import android.content.Context
import btools.router.AppRoute
import btools.router.OsmNodeNamed
import btools.router.OsmTrack
import btools.router.RoutingContext
import btools.router.RoutingEngine
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import kotlin.math.PI
import kotlin.math.atan2
import kotlin.math.cos

/** Routes on the phone (BRouter), in the form static/js/maps.js uses. */
class Router(private val context: Context, private val folder: File, private val names: Names) {
    private val profiles = File(context.noBackupFilesDir, "profiles")

    private fun profile(name: String): File {
        val version = File(profiles, "version")
        if (!version.exists() || version.readText() != BuildConfig.VERSION_NAME) {
            profiles.mkdirs()
            for (file in context.assets.list("brouter").orEmpty()) context.assets.open("brouter/$file").use { from -> File(profiles, file).outputStream().use { from.copyTo(it) } }
            version.writeText(BuildConfig.VERSION_NAME)
        }
        return File(profiles, name)
    }

    private fun track(from: DoubleArray, to: DoubleArray, mode: String, avoid: Set<String>, alternative: Int): OsmTrack {
        fun point(p: DoubleArray, title: String) = OsmNodeNamed().apply { name = title; ilat = ((p[0] + 90) * 1e6 + .5).toInt(); ilon = ((p[1] + 180) * 1e6 + .5).toInt() }
        val settings = RoutingContext().apply {
            localFunction = profile(when (mode) { "bike" -> "trekking.brf"; "foot" -> "hiking-mountain.brf"; else -> "car-fast.brf" }).path
            memoryclass = 128; keyValues = HashMap(); setAlternativeIdx(alternative)
            keyValues["turnInstructionMode"] = "3"  // 1 ("choose yourself") gives none here
            if (mode == "car") {
                keyValues["vmax"] = "130"
                if ("highway" in avoid) keyValues["avoid_motorways"] = "1"
                if ("toll" in avoid) keyValues["avoid_toll"] = "1"
            }
        }
        val engine = RoutingEngine(null, null, folder, arrayListOf(point(from, "from"), point(to, "to")), settings)
        engine.quite = true; engine.doRun(60000)
        engine.errorMessage?.let { throw IOException(it) }
        return engine.foundTrack?.takeIf { it.nodes.size > 1 } ?: throw IOException("no route")
    }

    @Synchronized fun route(points: List<DoubleArray>, mode: String, avoid: Set<String>, alternatives: Boolean): JSONObject {
        val list = ArrayList<JSONObject>()
        list.add(join(points.zipWithNext { a, b -> track(a, b, mode, avoid, 0) }, mode))
        if (alternatives && meters(points[0][0], points[0][1], points[1][0], points[1][1]) < 60000) {
            try { list.add(join(listOf(track(points[0], points[1], mode, avoid, 1)), mode)) } catch (e: Exception) { /* one route is enough */ }
        }
        return JSONObject().put("routes", JSONArray(list.distinctBy { it.getDouble("length").toString() + it.getInt("time") }))
    }

    private fun join(tracks: List<OsmTrack>, mode: String): JSONObject {
        val line = JSONArray(); val steps = JSONArray(); val ends = JSONArray(); val roads = HashMap<String, Double>()
        var time = 0.0; var length = 0.0; var toll = false; var ferry = false
        for (track in tracks) {
            val nodes = track.nodes; val lat = DoubleArray(nodes.size) { nodes[it].iLat / 1e6 - 90 }; val lng = DoubleArray(nodes.size) { nodes[it].iLon / 1e6 - 180 }
            val base = if (line.length() == 0) 0 else line.length() - 1; val sum = DoubleArray(nodes.size)
            for (i in nodes.indices) {
                if (i > 0) sum[i] = sum[i - 1] + meters(lat[i - 1], lng[i - 1], lat[i], lng[i])
                if (i > 0 || base == 0) line.put(JSONArray().put(lat[i]).put(lng[i]))
                val way = " " + AppRoute.way(nodes[i]) + " "; toll = toll || " toll=yes " in way; ferry = ferry || " route=ferry " in way
            }
            // Traffic lights and crossings are not part of the model.
            val slow = if (mode == "car") 1.08 else 1.0
            fun at(i: Int) = nodes[i].time.toDouble() * slow
            val turns = ArrayList<Triple<Int, Int, Int>>(); turns.add(Triple(0, 1, 0))
            for (turn in AppRoute.turns(track)) TYPES[turn.command]?.let { if (turn.at in 1 until nodes.size - 1) turns.add(Triple(turn.at, it, turn.exit)) }
            turns.add(Triple(nodes.size - 1, 4, 0))
            for ((n, turn) in turns.withIndex()) {
                val (from, type, exit) = turn; val to = if (n + 1 < turns.size) turns[n + 1].first else from
                val road = if (from < to) roadAfter(lat, lng, sum, from, to, if (type == 26) 70.0 else 30.0) else ""; val part = (sum[to] - sum[from]) / 1000
                if (road.isNotEmpty()) roads[road] = (roads[road] ?: 0.0) + part
                // Where the roundabout ends; the step itself goes on to the next turn.
                var out = from; if (type == 26) while (out < to && " junction=roundabout " in " " + AppRoute.way(nodes[out + 1]) + " ") out++
                steps.put(JSONObject().put("type", type).put("road", road).put("toward", "").put("exit", "").put("count", exit).put("at", base + from).put("end", base + to).put("out", if (out > from) base + out else JSONObject.NULL).put("length", part).put("time", at(to) - at(from)))
            }
            time += at(nodes.size - 1); length += sum.last() / 1000; ends.put(base + nodes.size - 1)
        }
        return JSONObject().put("time", time.toInt()).put("length", length).put("line", line).put("steps", steps).put("ends", ends)
            .put("notes", JSONArray(listOfNotNull("Maut".takeIf { toll }, "Fähre".takeIf { ferry })))
            .put("via", roads.entries.sortedByDescending { it.value }.take(2).joinToString(", ") { it.key })
    }

    /** The road shortly after a turn, or further on if that piece has no name. */
    private fun roadAfter(lat: DoubleArray, lng: DoubleArray, sum: DoubleArray, from: Int, to: Int, first: Double): String {
        for (ahead in listOf(first, 90.0, 200.0)) {
            val goal = sum[from] + minOf(ahead, (sum[to] - sum[from]) * .6); var i = from
            while (i < to - 1 && sum[i + 1] < goal) i++
            val part = if (sum[i + 1] > sum[i]) (goal - sum[i]) / (sum[i + 1] - sum[i]) else 0.0
            val heading = atan2((lng[i + 1] - lng[i]) * cos(lat[i] * PI / 180), lat[i + 1] - lat[i]) * 180 / PI
            names.road(lat[i] + (lat[i + 1] - lat[i]) * part, lng[i] + (lng[i + 1] - lng[i]) * part, heading, 15.0).let { if (it.isNotEmpty()) return it }
        }
        return ""
    }

    /** Turns of BRouter as maneuver types of Valhalla; "straight on" is not worth a word. */
    private companion object {
        val TYPES = mapOf(2 to 15, 3 to 16, 4 to 14, 5 to 10, 6 to 9, 7 to 11, 8 to 24, 9 to 23, 10 to 13, 11 to 12, 13 to 26, 14 to 26, 15 to 13, 17 to 21, 18 to 20)
    }
}
