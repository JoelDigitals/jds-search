package com.joeldigitals.jdsmaps

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import java.io.ByteArrayInputStream
import java.io.File
import java.util.zip.GZIPInputStream

class Area(val id: Long, val name: String, val box: Box, val state: String, val done: Int, val total: Int, val bytes: Long, val at: Long, val note: String)

/** Tiles, names and road data on the phone. Everything that belongs to a downloaded area is "kept"; the rest is a cache. */
class MapStore(context: Context) : SQLiteOpenHelper(context, File(context.noBackupFilesDir, "map.db").path, null, 1) {
    init { setWriteAheadLoggingEnabled(true) }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE tile (z INTEGER, x INTEGER, y INTEGER, data BLOB, kept INTEGER, used INTEGER, PRIMARY KEY (z, x, y))")
        db.execSQL("CREATE TABLE area (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, south REAL, west REAL, north REAL, east REAL, state TEXT, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0, bytes INTEGER DEFAULT 0, at INTEGER, note TEXT DEFAULT '')")
        db.execSQL("CREATE TABLE spot (id INTEGER PRIMARY KEY, x INTEGER, y INTEGER, name TEXT, norm TEXT, kind TEXT, lat REAL, lng REAL)")
        db.execSQL("CREATE INDEX spot_tile ON spot (x, y)")
        db.execSQL("CREATE INDEX spot_kind ON spot (kind)")
        db.execSQL("CREATE TABLE cell (square INTEGER, sub INTEGER, data BLOB, PRIMARY KEY (square, sub))")
        db.execSQL("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    }

    override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) = Unit

    fun meta(key: String): String? = readableDatabase.rawQuery("SELECT value FROM meta WHERE key = ?", arrayOf(key)).use { if (it.moveToFirst()) it.getString(0) else null }
    fun meta(key: String, value: String) = writableDatabase.execSQL("INSERT OR REPLACE INTO meta VALUES (?, ?)", arrayOf(key, value))

    /** Compressed tile, or null. */
    fun tile(z: Int, x: Int, y: Int): ByteArray? =
        readableDatabase.rawQuery("SELECT data FROM tile WHERE z = $z AND x = $x AND y = $y", null).use { if (it.moveToFirst()) it.getBlob(0) else null }

    fun isKept(z: Int, x: Int, y: Int): Boolean =
        readableDatabase.rawQuery("SELECT 1 FROM tile WHERE z = $z AND x = $x AND y = $y AND kept = 1", null).use { it.moveToFirst() }

    fun cache(z: Int, x: Int, y: Int, data: ByteArray) =
        writableDatabase.execSQL("INSERT OR IGNORE INTO tile VALUES (?, ?, ?, ?, 0, ?)", arrayOf(z, x, y, data, System.currentTimeMillis()))

    /** Stores a tile of an area together with the names in it. */
    fun keep(z: Int, x: Int, y: Int, data: ByteArray) {
        val spots = if (z == 14) Names.read(unzip(data), x, y) else emptyList()
        change { db ->
            db.execSQL("INSERT OR REPLACE INTO tile VALUES (?, ?, ?, ?, 1, ?)", arrayOf(z, x, y, data, System.currentTimeMillis()))
            db.execSQL("DELETE FROM spot WHERE x = $x AND y = $y AND $z = 14")
            val insert = db.compileStatement("INSERT INTO spot (x, y, name, norm, kind, lat, lng) VALUES (?, ?, ?, ?, ?, ?, ?)")
            for (s in spots) {
                insert.bindLong(1, x.toLong()); insert.bindLong(2, y.toLong()); insert.bindString(3, s.name); insert.bindString(4, s.norm)
                insert.bindString(5, s.kind); insert.bindDouble(6, s.lat); insert.bindDouble(7, s.lng); insert.executeInsert()
            }
        }
    }

    /** Old tiles of the cache go once there are more than 80 MB of them. */
    fun tidy() {
        val size = readableDatabase.rawQuery("SELECT COUNT(*), SUM(LENGTH(data)) FROM tile WHERE kept = 0", null).use { it.moveToFirst(); if (it.getLong(1) > 80L shl 20) it.getLong(0) else 0 }
        if (size > 0) writableDatabase.execSQL("DELETE FROM tile WHERE rowid IN (SELECT rowid FROM tile WHERE kept = 0 ORDER BY used LIMIT ${size / 2})")
    }

    fun areas(): List<Area> = readableDatabase.rawQuery("SELECT id, name, south, west, north, east, state, done, total, bytes, at, note FROM area ORDER BY id DESC", null).use {
        val list = ArrayList<Area>()
        while (it.moveToNext()) list.add(Area(it.getLong(0), it.getString(1), Box(it.getDouble(2), it.getDouble(3), it.getDouble(4), it.getDouble(5)), it.getString(6), it.getInt(7), it.getInt(8), it.getLong(9), it.getLong(10), it.getString(11)))
        list
    }
    fun area(id: Long) = areas().firstOrNull { it.id == id }

    fun addArea(name: String, box: Box): Long = writableDatabase.insertOrThrow("area", null, ContentValues().apply {
        put("name", name); put("south", box.south); put("west", box.west); put("north", box.north); put("east", box.east)
        put("state", "waiting"); put("at", System.currentTimeMillis())
    })
    fun setArea(id: Long, vararg values: Pair<String, Any>) {
        writableDatabase.update("area", ContentValues().apply { for ((k, v) in values) when (v) { is Int -> put(k, v); is Long -> put(k, v); else -> put(k, v.toString()) } }, "id = $id", null)
    }

    /** Removes an area; what another area also needs stays. */
    fun deleteArea(area: Area) {
        val others = areas().filter { it.id != area.id }.map { it.box }
        change { db ->
            for (z in 0..14) for (x in area.box.columns(z)) for (y in area.box.rows(z)) {
                if (others.any { it.covers(z, x, y) }) continue
                db.execSQL("DELETE FROM tile WHERE z = $z AND x = $x AND y = $y")
                if (z == 14) db.execSQL("DELETE FROM spot WHERE x = $x AND y = $y")
            }
            db.execSQL("DELETE FROM area WHERE id = ${area.id}")
        }
    }

    fun change(use: (SQLiteDatabase) -> Unit) {
        val db = writableDatabase
        db.beginTransactionNonExclusive()
        try { use(db); db.setTransactionSuccessful() } finally { db.endTransaction() }
    }

    companion object { fun unzip(data: ByteArray): ByteArray = GZIPInputStream(ByteArrayInputStream(data)).use { it.readBytes() } }
}
