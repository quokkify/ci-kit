#!/usr/bin/env bash
# Compile, test, package, and Maven-test the executable Java fixture in isolation,
# then check the setup-java-gradle dependency resolution init script with Gradle.
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
temporary_root="$(mktemp -d "${TMPDIR:-/tmp}/project-toolkit-java-fixture-XXXXXX")"
server_pid=""
stop_server() {
  if [[ -n "$server_pid" ]]; then
    kill "$server_pid" 2>/dev/null || true
    wait "$server_pid" 2>/dev/null || true
    server_pid=""
  fi
}
cleanup() {
  stop_server
  rm -rf -- "$temporary_root"
}
trap cleanup EXIT INT TERM
fixture="$temporary_root/java"
cp -R -- "$root/tests/fixtures/java" "$fixture"
cd -- "$fixture"

mkdir -p build/classes build/test-classes
javac -Xlint:all -d build/classes src/toolkit/App.java
javac -Xlint:all -cp build/classes -d build/test-classes test/toolkit/AppTest.java
java -cp build/classes:build/test-classes toolkit.AppTest
jar --create --file build/toolkit-java-fixture.jar -C build/classes .
if command -v mvn >/dev/null 2>&1; then
  mvn --batch-mode --no-transfer-progress test
elif [[ "${REQUIRE_MAVEN:-0}" == "1" ]]; then
  echo "Maven is required but not installed." >&2
  exit 1
else
  echo "Maven is not installed; skipping the Maven test stage." >&2
fi

echo "java fixture: OK"

gradle_command="${GRADLE:-gradle}"
if ! command -v "$gradle_command" >/dev/null 2>&1; then
  if [[ "${REQUIRE_GRADLE:-0}" == "1" ]]; then
    echo "Gradle is required but not installed." >&2
    exit 1
  fi
  echo "Gradle is not installed; skipping the Gradle dependency resolution stage." >&2
  exit 0
fi

init_script="$root/actions/setup-java-gradle/resolve-dependencies.init.gradle"
gradle_fixture="$temporary_root/gradle-resolve"
repository="$temporary_root/maven-repository"
library="$repository/org/example/fixture/lib/1.0"
cp -R -- "$root/tests/fixtures/gradle-resolve" "$gradle_fixture"

# The fixture's only external dependency is generated here and served from a local Maven repository.
mkdir -p "$temporary_root/lib-src/fixture/lib" "$temporary_root/lib-classes" "$library"
cat > "$temporary_root/lib-src/fixture/lib/Greeting.java" <<'JAVA'
package fixture.lib;

public final class Greeting {
  private Greeting() {
  }

  public static String text() {
    return "fixture";
  }
}
JAVA
javac -d "$temporary_root/lib-classes" "$temporary_root/lib-src/fixture/lib/Greeting.java"
jar --create --file "$library/lib-1.0.jar" -C "$temporary_root/lib-classes" .
cat > "$library/lib-1.0.pom" <<'POM'
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>org.example.fixture</groupId>
  <artifactId>lib</artifactId>
  <version>1.0</version>
</project>
POM

port="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
repository_url="http://127.0.0.1:$port/"
python3 -m http.server --bind 127.0.0.1 --directory "$repository" "$port" >"$temporary_root/http-server.log" 2>&1 &
server_pid=$!
for (( attempt = 1; ; attempt++ )); do
  if python3 -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=1)' "$repository_url" 2>/dev/null; then
    break
  fi
  if (( attempt >= 50 )) || ! kill -0 "$server_pid" 2>/dev/null; then
    echo "The local Maven repository server did not start:" >&2
    cat -- "$temporary_root/http-server.log" >&2
    exit 1
  fi
  sleep 0.2
done

run_gradle() {
  local gradle_home="$1" log="$2"
  shift 2
  set +e
  GRADLE_USER_HOME="$gradle_home" "$gradle_command" --no-daemon --console=plain \
    --project-dir "$gradle_fixture" "-PfixtureRepo=$repository_url" "$@" >"$log" 2>&1
  local status=$?
  set -e
  return "$status"
}

resolve_log="$temporary_root/resolve.log"
# :mixed has its own stage below, against an unreachable repository.
if ! run_gradle "$temporary_root/gradle-home" "$resolve_log" --init-script "$init_script" ciKitResolveDependencies \
  --exclude-task :mixed:ciKitResolveDependencies; then
  cat -- "$resolve_log" >&2
  echo "gradle fixture: resolving the dependencies failed" >&2
  exit 1
fi
expected_skip="ci-kit: :tools skipped configurations that are not meant to be resolved: project:lintToolClasspath"
if ! grep -qxF -- "$expected_skip" "$resolve_log"; then
  cat -- "$resolve_log" >&2
  echo "gradle fixture: the unresolvable configuration of :tools was not reported" >&2
  exit 1
fi
expected_selection_skip="ci-kit: :selection skipped configurations that are not meant to be resolved: project:variantProbeClasspath"
if ! grep -qxF -- "$expected_selection_skip" "$resolve_log"; then
  cat -- "$resolve_log" >&2
  echo "gradle fixture: the variant selection failure of :selection was not skipped and reported" >&2
  exit 1
fi
if grep -q "Could not" "$resolve_log"; then
  cat -- "$resolve_log" >&2
  echo "gradle fixture: the resolve output repeats Gradle failure text" >&2
  exit 1
fi

stop_server
offline_log="$temporary_root/offline.log"
if ! run_gradle "$temporary_root/gradle-home" "$offline_log" --offline :app:compileJava; then
  cat -- "$offline_log" >&2
  echo "gradle fixture: the offline build after resolving failed" >&2
  exit 1
fi

unreachable_log="$temporary_root/unreachable.log"
if run_gradle "$temporary_root/gradle-home-unreachable" "$unreachable_log" --init-script "$init_script" ciKitResolveDependencies; then
  cat -- "$unreachable_log" >&2
  echo "gradle fixture: resolving from an unreachable repository succeeded" >&2
  exit 1
fi
unreachable_request="Could not GET '${repository_url}org/example/fixture/lib/1.0/lib-1.0.pom'"
if ! grep -qF -- "$unreachable_request" "$unreachable_log" || ! grep -qF -- "Connection refused" "$unreachable_log"; then
  cat -- "$unreachable_log" >&2
  echo "gradle fixture: the unreachable repository failure lost Gradle's own request and connection text" >&2
  exit 1
fi

# A download failure must fail the task even when a skippable failure of the same configuration comes first.
mixed_log="$temporary_root/mixed.log"
if run_gradle "$temporary_root/gradle-home-mixed" "$mixed_log" --init-script "$init_script" :mixed:ciKitResolveDependencies; then
  cat -- "$mixed_log" >&2
  echo "gradle fixture: a download failure behind a variant selection failure was skipped" >&2
  exit 1
fi
if ! grep -qF -- "$unreachable_request" "$mixed_log"; then
  cat -- "$mixed_log" >&2
  echo "gradle fixture: the mixed configuration failure lost Gradle's own request text" >&2
  exit 1
fi
if grep -q "^ci-kit: :mixed skipped" "$mixed_log"; then
  cat -- "$mixed_log" >&2
  echo "gradle fixture: the mixed configuration was reported as skipped" >&2
  exit 1
fi

echo "gradle fixture: OK"
