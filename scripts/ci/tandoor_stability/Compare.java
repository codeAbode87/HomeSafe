import com.skydoves.compose.stability.gradle.ParameterInfo;
import com.skydoves.compose.stability.gradle.StabilityComparisonKt;
import com.skydoves.compose.stability.gradle.StabilityEntry;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

class Compare {
    final Map<String, StabilityEntry> baseline = new LinkedHashMap<>();
    final Map<String, StabilityEntry> current = new LinkedHashMap<>();

    public static void main(String[] args) throws IOException {
        var modules = new LinkedHashMap<String, Compare>();
        var reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        for (String line; (line = reader.readLine()) != null;) {
            String[] fields = line.split("\t");
            var module = modules.computeIfAbsent(fields[0], key -> new Compare());
            var entries = fields[1].equals("baseline") ? module.baseline : module.current;
            var params = new ArrayList<ParameterInfo>();
            for (int i = 5; i < fields.length; i += 2) {
                params.add(new ParameterInfo(fields[i], "", fields[i + 1], null));
            }
            // StabilityCheckTask indexes both inputs by qualifiedName, last overload wins.
            String name = fields[2];
            entries.put(name, new StabilityEntry(name, name, "public", params, "Unit",
                Boolean.parseBoolean(fields[3]), Boolean.parseBoolean(fields[4])));
        }
        int differences = 0;
        for (var pair : modules.entrySet()) {
            var module = pair.getValue();
            var changes = StabilityComparisonKt.compareStability(
                module.current, module.baseline, false, List.of());
            for (var change : changes) {
                System.err.println(pair.getKey() + " " + change.format());
            }
            differences += changes.size();
        }
        if (modules.isEmpty() || differences != 0) System.exit(1);
        System.out.println("Compose stability passed for " + modules.size() + " modules");
    }
}
