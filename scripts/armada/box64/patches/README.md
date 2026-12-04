# Box64 container patches

Source: https://github.com/ptitSeb/box64/commit/76a690cf67ccdfd45900751873d972954001b12c

This is a 0.4.5 development snapshot. Keep the commit in `ArmadaOS.Dockerfile`,
`build-box64.sh`, and `rpm/box64-armada.spec` aligned.

## proc-self-maps.patch

.NET module enumeration needs full paths for anonymous ELF code mappings.
The patch names those mappings, hides the host stack label, and provides
independent read-only snapshots for `open`, `open64`, `fopen`, and `fopen64`
through upstream's shared `open_special_case` path. Snapshots use `memfd_create`
with a `tmpfile` fallback, preserve close-on-exec, and escape embedded newlines.

The i386 `__sched_cpualloc` and `__sched_cpufree` wrappers are supplied upstream
by commit `a83b0accf` (#4381), so no local allocator patch is needed.

Refresh the patch against the pinned tree. Check forward application with
`patch --fuzz=0`, reverse application for cached builds, native ARM64 compilation
with `BOX32=ON`, and both x86-64 and i386 guests. Verify .NET module enumeration
before treating a new commit as validated for modded games.
