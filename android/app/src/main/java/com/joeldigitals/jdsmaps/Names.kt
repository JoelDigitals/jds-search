package com.joeldigitals.jdsmaps

import org.json.JSONArray
import org.json.JSONObject
import java.text.Normalizer
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot

class Spot(val id: Long, val name: String, val norm: String, val kind: String, val lat: Double, val lng: Double)

/** Metres between two points; exact enough for a few kilometres. */
fun meters(aLat: Double, aLng: Double, bLat: Double, bLng: Double) = hypot((bLat - aLat) * 111320, (bLng - aLng) * 111320 * cos(aLat * PI / 180))

/** Search without internet, in the names of the downloaded tiles. */
class Names(private val store: MapStore) {
    private class Road(val name: String, val points: DoubleArray)
    private val towns = listOf("city", "town", "village", "suburb", "hamlet")
    private val roads = object : LinkedHashMap<Long, List<Road>>(32, .75f, true) { override fun removeEldestEntry(eldest: Map.Entry<Long, List<Road>>) = size > 24 }

    private fun query(where: String, vararg args: String): List<Spot> =
        store.readableDatabase.rawQuery("SELECT id, name, norm, kind, lat, lng FROM spot WHERE $where", args).use {
            val list = ArrayList<Spot>()
            while (it.moveToNext()) list.add(Spot(it.getLong(0), it.getString(1), it.getString(2), it.getString(3), it.getDouble(4), it.getDouble(5)))
            list
        }

    private fun places() = query("kind IN ('city', 'town', 'village', 'suburb')").distinctBy { it.name + (it.lat * 50).toInt() }
    /** The town around a point: larger ones reach further. */
    private fun town(places: List<Spot>, lat: Double, lng: Double) = places.filter { it.kind != "suburb" }
        .minByOrNull { meters(lat, lng, it.lat, it.lng) / when (it.kind) { "city" -> 4.0; "town" -> 2.0; else -> 1.0 } }
        ?.takeIf { meters(lat, lng, it.lat, it.lng) < 15000 }

    fun search(text: String, lat: Double, lng: Double, limit: Int): JSONObject {
        val words = norm(text).trim().split(" ").filter { it.isNotEmpty() }
        val real = words.filter { w -> w.none(Char::isDigit) || words.size == 1 }.sortedByDescending { it.length }
        val places = places()
        var found = emptyList<Pair<Spot, Spot?>>()
        for (first in real) {
            found = query("norm LIKE ? LIMIT 4000", "% $first%").map { it to if (it.kind in towns) null else town(places, it.lat, it.lng) }
                .filter { (spot, town) -> real.all { w -> " $w" in spot.norm || (town != null && " $w" in town.norm) } }
            if (found.isNotEmpty()) break
        }
        val whole = " " + real.joinToString(" ")
        val sorted = found.sortedBy { (spot, _) ->
            val rank = towns.indexOf(spot.kind)
            (if (rank >= 0) rank * 3.0 else if (spot.kind == "street") 14.0 else 16.0) - (if (spot.norm == norm(words.joinToString(" "))) 10 else if (spot.norm.startsWith(whole)) 4 else 0) + meters(lat, lng, spot.lat, spot.lng) / 5000
        }.distinctBy { (spot, town) -> spot.name + "|" + (town?.name ?: spot.kind) + if (spot.kind == "street" || spot.kind in towns) "" else (spot.lat * 2000).toInt() }
        return answer(sorted.take(limit))
    }

    fun nearby(kinds: List<String>, box: Box): JSONObject {
        val places = places(); val marks = kinds.joinToString(",") { "?" }
        return answer(query("kind IN ($marks) AND lat BETWEEN ${box.south} AND ${box.north} AND lng BETWEEN ${box.west} AND ${box.east} LIMIT 120", *kinds.toTypedArray())
            .distinctBy { it.name + (it.lat * 3000).toInt() }.take(80).map { it to town(places, it.lat, it.lng) })
    }

    fun reverse(lat: Double, lng: Double): JSONObject {
        val places = places(); val town = town(places, lat, lng)
        val near = query("lat BETWEEN ${lat - .0007} AND ${lat + .0007} AND lng BETWEEN ${lng - .0011} AND ${lng + .0011} AND kind NOT IN ('street', 'city', 'town', 'village', 'suburb')")
            .minByOrNull { meters(lat, lng, it.lat, it.lng) }?.takeIf { meters(lat, lng, it.lat, it.lng) < 50 }
        val road = if (near == null) road(lat, lng, null, 50.0) else ""
        val spot = near ?: if (road.isNotEmpty()) Spot(0, road, "", "street", lat, lng) else town ?: return answer(emptyList())
        return answer(listOf(spot to town.takeIf { it !== spot }))
    }

    private fun answer(list: List<Pair<Spot, Spot?>>) = JSONObject().put("places", JSONArray(list.map { (spot, town) ->
        JSONObject().put("id", "f" + spot.lat + "," + spot.lng).put("name", spot.name).put("kind", spot.kind).put("key", if (spot.kind in towns) "place" else spot.kind)
            .put("address", town?.name ?: "").put("lat", spot.lat).put("lng", spot.lng)
    }))

    /** Name of the road at a point; with a direction (degrees) only roads that run that way. */
    fun road(lat: Double, lng: Double, heading: Double?, reach: Double): String {
        val x = Grid.cell(Grid.x(lng, 14), 14); val y = Grid.cell(Grid.y(lat, 14), 14)
        var best = ""; var least = reach; val stretch = 111320 * cos(lat * PI / 180)
        for (road in roadsOf(x, y)) for (i in 0 until road.points.size / 2 - 1) {
            val ax = (road.points[2 * i + 1] - lng) * stretch; val ay = (road.points[2 * i] - lat) * 111320
            val bx = (road.points[2 * i + 3] - lng) * stretch; val by = (road.points[2 * i + 2] - lat) * 111320
            val dx = bx - ax; val dy = by - ay; val square = dx * dx + dy * dy
            if (square == 0.0) continue
            val t = (-(ax * dx + ay * dy) / square).coerceIn(0.0, 1.0); val away = hypot(ax + t * dx, ay + t * dy)
            if (away >= least) continue
            if (heading != null) { val turn = abs((atan2(dx, dy) * 180 / PI - heading + 720) % 180); if (minOf(turn, 180 - turn) > 35) continue }
            least = away; best = road.name
        }
        return best
    }

    private fun roadsOf(x: Int, y: Int): List<Road> = synchronized(roads) {
        roads.getOrPut(x.toLong() shl 20 or y.toLong()) {
            val data = store.tile(14, x, y) ?: return emptyList()
            VectorTile(MapStore.unzip(data), setOf("transportation_name")).features.flatMap { f ->
                val name = title(f)
                if (name.isEmpty()) emptyList() else f.lines.map { line -> Road(name, DoubleArray(line.size) { i -> if (i % 2 == 0) Grid.lat(y + line[i + 1] / f.extent.toDouble(), 14) else Grid.lng(x + line[i - 1] / f.extent.toDouble(), 14) }) }
            }
        }
    }

    companion object {
        private val kept = Regex("[^a-z0-9]+")
        private fun title(f: VectorTile.Feature): String {
            val name = f.tags["name:de"] ?: f.tags["name:latin"] ?: f.tags["name"] ?: ""; val ref = f.tags["ref"] ?: ""
            return if (f.layer == "transportation_name" && (name.isEmpty() || f.tags["class"] == "motorway")) ref.ifEmpty { name } else name
        }

        /** " hauptstrasse 5": lower case, no accents, every word after a space. */
        fun norm(text: String): String {
            val plain = Normalizer.normalize(text.lowercase().replace("ß", "ss"), Normalizer.Form.NFD).replace(Regex("\\p{M}+"), "")
            return " " + plain.replace(kept, " ").trim().replace(Regex("str(?= |$)"), "strasse")
        }

        fun read(data: ByteArray, x: Int, y: Int): List<Spot> {
            val list = ArrayList<Spot>(); val seen = HashSet<String>()
            for (f in VectorTile(data, setOf("place", "poi", "transportation_name")).features) {
                val line = f.lines.maxByOrNull { it.size } ?: continue; val name = title(f)
                val kind = if (f.layer == "transportation_name") "street" else (f.tags["subclass"] ?: "").ifEmpty { f.tags["class"] ?: "" }
                val middle = line.size / 4 * 2; val px = line[middle]; val py = line[middle + 1]
                // The edge of a tile repeats what belongs to its neighbour.
                if (px < 0 || py < 0 || px >= f.extent || py >= f.extent) continue
                if (kind == "street" && (f.tags["class"] == "motorway" || !seen.add(name))) continue
                if (name.isEmpty() && kind !in setOf("fuel", "charging_station", "atm", "parking", "bus_stop")) continue
                list.add(Spot(0, name.ifEmpty { mapOf("fuel" to "Tankstelle", "charging_station" to "Ladesäule", "atm" to "Geldautomat", "parking" to "Parkplatz", "bus_stop" to "Haltestelle")[kind]!! }, norm(name), kind, Grid.lat(y + py / f.extent.toDouble(), 14), Grid.lng(x + px / f.extent.toDouble(), 14)))
            }
            return list
        }
    }
}
