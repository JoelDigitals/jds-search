package btools.router;

import java.util.ArrayList;
import java.util.List;

/** Reads the turns of a BRouter track; its fields are only visible inside this package. */
public final class AppRoute {
    public static final class Turn {
        public int at, command, exit;
    }

    public static List<Turn> turns(OsmTrack track) {
        List<Turn> list = new ArrayList<>();
        if (track.voiceHints == null) return list;
        for (VoiceHint hint : track.voiceHints.list) {
            Turn turn = new Turn();
            turn.at = hint.indexInTrack;
            turn.command = hint.cmd;
            turn.exit = Math.abs(hint.getExitNumber());
            list.add(turn);
        }
        return list;
    }

    /** Tags of the way that leads to this point, like "highway=primary toll=yes". */
    public static String way(OsmPathElement node) {
        return node.message == null || node.message.wayKeyValues == null ? "" : node.message.wayKeyValues;
    }
}
