//! strace output to consumed facts, or "not shared" with its reason (model §5).

const std = @import("std");
const Allocator = std.mem.Allocator;
const ensure = @import("ensure.zig");

const Dependency = struct { slot: []const u8, digest: ?[]const u8 };

const version_control_probes = [_][]const u8{ ".git", ".git/pyvenv.cfg", ".git/conda-meta/history" };
const builtin_bound = [_][]const u8{ "/dev/null", "/dev/random", "/dev/urandom", "/proc/self", "/etc/ld.so.preload" };

/// Holds the names one question touched, and nothing of the project beyond them.
const Reading = struct {
    arena: Allocator,
    root: []const u8,
    bound: []const u8,
    seen: std.StringArrayHashMapUnmanaged(?[]const u8) = .empty,
    created: std.StringHashMapUnmanaged(void) = .empty,
    installed: std.StringArrayHashMapUnmanaged(void) = .empty,
    alive: std.StringHashMapUnmanaged(void) = .empty,
    half: std.StringHashMapUnmanaged([]const u8) = .empty,
    first: ?[]const u8 = null,
    refused: ?[]const u8 = null,

    fn line(self: *Reading, text: []const u8) !void {
        var rest = std.mem.trimLeft(u8, text, " ");
        var pid: []const u8 = "";
        const digits = std.mem.indexOfNone(u8, rest, "0123456789") orelse return;
        if (digits > 0) {
            pid = rest[0..digits];
            rest = std.mem.trimLeft(u8, rest[digits..], " ");
        }
        if (self.first == null) self.first = pid;
        if (std.mem.startsWith(u8, rest, "+++")) {
            _ = self.alive.remove(pid);
            return;
        }
        if (std.mem.endsWith(u8, rest, "<unfinished ...>")) {
            try self.half.put(self.arena, pid, rest[0 .. rest.len - "<unfinished ...>".len]);
            return;
        }
        if (std.mem.startsWith(u8, rest, "<... ")) {
            const end = std.mem.indexOf(u8, rest, "resumed>") orelse return;
            const start = self.half.get(pid) orelse return;
            rest = try std.mem.concat(self.arena, u8, &.{ start, rest[end + "resumed>".len ..] });
        }
        try self.call(pid, rest);
    }

    fn call(self: *Reading, pid: []const u8, text: []const u8) !void {
        const open = std.mem.indexOfScalar(u8, text, '(') orelse return;
        const returns_at = std.mem.lastIndexOf(u8, text, " = ") orelse return;
        const name = text[0..open];
        const args = text[open + 1 .. returns_at];
        const returned = text[returns_at + 3 ..];
        const failed = std.mem.startsWith(u8, returned, "-1");
        const absent = failed and (std.mem.indexOf(u8, returned, "ENOENT") != null or std.mem.indexOf(u8, returned, "ENOTDIR") != null);

        if (is(name, &.{ "clone", "clone3", "fork", "vfork" })) {
            const child = returned[0 .. std.mem.indexOfNone(u8, returned, "0123456789") orelse returned.len];
            if (!failed and child.len > 0 and !std.mem.eql(u8, child, "0")) try self.alive.put(self.arena, child, {});
            return;
        }
        if (std.mem.eql(u8, name, "connect")) {
            if (std.mem.indexOf(u8, args, "AF_INET") != null) self.refuse("network");
            // A service that was not there was still looked for; the C library asks nscd by itself.
            if (std.mem.indexOf(u8, args, "AF_UNIX") != null and std.mem.indexOf(u8, args, "/nscd/socket") == null) self.refuse("service");
            return;
        }
        if (is(name, &.{ "sendto", "sendmsg", "sendmmsg" })) {
            if (std.mem.indexOf(u8, args, "sa_family=AF_INET") != null) self.refuse("network");
            return;
        }
        if (std.mem.eql(u8, name, "getdents64")) {
            const path = annotated(args) orelse return;
            if (!failed) try self.listing(path);
            return;
        }
        if (std.mem.eql(u8, name, "execve") or std.mem.eql(u8, name, "execveat")) {
            // The first process may start the question; any other program reads its environment unseen.
            if (!failed and !std.mem.eql(u8, pid, self.first.?)) self.refuse("subprocess environment");
        }

        const first = try self.quoted(args) orelse return;
        // What a descriptor says about itself: whatever opened it by name was traced.
        if (first.text.len == 0) return;
        const path = try self.resolve(args[0..first.at], first.text);
        // What one test leaves in pytest's cache for another is that test's answer, which no fact names.
        if (std.mem.indexOf(u8, path, "/.pytest_cache/v/") != null) return self.refuse("another question's answer");
        if (is(name, &.{ "mkdir", "mkdirat", "mknod", "mknodat" })) {
            if (!failed) try self.created.put(self.arena, path, {});
            return;
        }
        if (is(name, &.{ "rename", "renameat", "renameat2", "link", "linkat", "symlink", "symlinkat" })) {
            const to = try self.quoted(args[first.end..]) orelse return;
            if (!failed) try self.created.put(self.arena, try self.resolve(args[first.end..][0..to.at], to.text), {});
            if (!std.mem.startsWith(u8, name, "symlink")) try self.read(path, absent);
            return;
        }
        if (is(name, &.{ "unlink", "unlinkat", "rmdir", "chmod", "fchmodat", "chown", "fchownat", "utimensat", "chdir" })) return;
        if (std.mem.startsWith(u8, name, "open") or std.mem.eql(u8, name, "creat")) {
            const flags = args[first.end..];
            const replaces = std.mem.indexOf(u8, flags, "O_TRUNC") != null or std.mem.indexOf(u8, flags, "O_EXCL") != null;
            if (!failed and (replaces or std.mem.eql(u8, name, "creat"))) {
                try self.created.put(self.arena, path, {});
                return;
            }
        }
        if (failed and !absent) return;
        // SHORTCUT: a write-only create or append reads nothing; the old size `tell()` gives goes unseen.
        if (!failed and std.mem.startsWith(u8, name, "open") and std.mem.indexOf(u8, args[first.end..], "O_WRONLY|O_CREAT") != null) return;
        try self.read(path, absent);
    }

    fn refuse(self: *Reading, reason: []const u8) void {
        if (self.refused == null) self.refused = reason;
    }

    const Quoted = struct { at: usize, end: usize, text: []const u8 };

    /// The first C string among `args`, unescaped.
    fn quoted(self: *Reading, args: []const u8) !?Quoted {
        // Pass over `<path>` annotations, which are never quoted.
        const at = std.mem.indexOfScalar(u8, args, '"') orelse return null;
        var out: std.ArrayList(u8) = .empty;
        var i = at + 1;
        while (i < args.len and args[i] != '"') : (i += 1) {
            if (args[i] != '\\' or i + 1 == args.len) {
                try out.append(self.arena, args[i]);
                continue;
            }
            i += 1;
            if (args[i] >= '0' and args[i] <= '7') {
                var byte: u8 = 0;
                var n: u8 = 0;
                while (n < 3 and i < args.len and args[i] >= '0' and args[i] <= '7') : (n += 1) {
                    byte = byte *% 8 +% (args[i] - '0');
                    i += 1;
                }
                i -= 1;
                try out.append(self.arena, byte);
            } else try out.append(self.arena, switch (args[i]) {
                'n' => '\n',
                't' => '\t',
                'r' => '\r',
                'v' => 11,
                'f' => 12,
                else => args[i],
            });
        }
        if (std.mem.startsWith(u8, args[i..], "\"...")) self.refuse("a path cut short in the trace");
        return .{ .at = at, .end = @min(i + 1, args.len), .text = out.items };
    }

    fn resolve(self: *Reading, before: []const u8, path: []const u8) ![]const u8 {
        const base = annotated(before) orelse self.root;
        if (path.len == 0) return base;
        return std.fs.path.resolvePosix(self.arena, &.{ base, path });
    }

    fn read(self: *Reading, path: []const u8, absent: bool) anyerror!void {
        if (self.created.contains(path) or isCache(path)) return;
        for (builtin_bound) |prefix| if (under(path, prefix) != null) return;
        if (isInstalled(path)) {
            if (!absent) try self.installed.put(self.arena, path, {});
            return;
        }
        // A prefix holding the root binds nothing inside it; one inside the root, such as its venv, does.
        var inner = std.mem.tokenizeScalar(u8, self.bound, '\n');
        while (inner.next()) |prefix| if (under(path, prefix) != null and under(self.root, prefix) == null) return;
        if (under(path, self.root)) |relative| {
            if (std.mem.eql(u8, relative, ".git") or std.mem.startsWith(u8, relative, ".git/")) {
                // Whether a directory is a virtual environment, as pytest's collection asks of each.
                for (version_control_probes) |probe| if (std.mem.eql(u8, relative, probe)) return;
                return self.refuse("a file outside the root");
            }
            if (absent) return self.note("file", relative, null);
            const stat = std.fs.cwd().statFile(path) catch return self.refuse("a file gone before it was read");
            if (stat.kind == .directory) return self.listing(path);
            const digest = ensure.fileDigest(std.fs.cwd(), path) orelse return self.refuse("a file that cannot be read");
            return self.note("file", relative, try self.arena.dupe(u8, &digest));
        }
        var lines = std.mem.tokenizeScalar(u8, self.bound, '\n');
        while (lines.next()) |prefix| if (under(path, prefix) != null or under(prefix, path) != null) return;
        if (under(self.root, path) != null) return;
        self.refuse("a file outside the root");
    }

    fn listing(self: *Reading, path: []const u8) !void {
        if (self.created.contains(path) or isCache(path)) return;
        if (isInstalled(path)) return self.installed.put(self.arena, path, {});
        const relative = under(path, self.root) orelse return self.read(path, false);
        var dir = std.fs.cwd().openDir(path, .{ .iterate = true }) catch return self.refuse("a directory gone before it was listed");
        defer dir.close();
        var names: std.ArrayList([]const u8) = .empty;
        var entries = dir.iterate();
        while (try entries.next()) |entry| {
            if (ensure.skipped(entry.name)) continue;
            const slash = if (entry.kind == .directory) "/" else "";
            try names.append(self.arena, try std.fmt.allocPrint(self.arena, "{s}{s}", .{ entry.name, slash }));
        }
        const digest = try ensure.listingDigest(self.arena, names.items);
        try self.note("listing", if (relative.len == 0) "." else relative, try self.arena.dupe(u8, &digest));
    }

    /// The first sighting of a name stands: a later one may follow the question's own change.
    fn note(self: *Reading, kind: []const u8, relative: []const u8, digest: ?[]const u8) !void {
        const slot = try std.fmt.allocPrint(self.arena, "{s}:{s}", .{ kind, if (relative.len == 0) "." else relative });
        const entry = try self.seen.getOrPut(self.arena, slot);
        if (!entry.found_existing) entry.value_ptr.* = digest;
    }
};

fn is(name: []const u8, names: []const []const u8) bool {
    for (names) |each| if (std.mem.eql(u8, name, each)) return true;
    return false;
}

/// A cache the interpreter or pytest writes beside the project; no part of a root.
fn isCache(path: []const u8) bool {
    return std.mem.indexOf(u8, path, "/__pycache__") != null or std.mem.indexOf(u8, path, "/.pytest_cache") != null;
}

fn isInstalled(path: []const u8) bool {
    return std.mem.indexOf(u8, path, "/site-packages") != null or std.mem.indexOf(u8, path, "/dist-packages") != null;
}

/// The path of the last `<...>` annotation that `-y` put on a descriptor.
fn annotated(text: []const u8) ?[]const u8 {
    const open = std.mem.indexOfScalar(u8, text, '<') orelse return null;
    const close = std.mem.indexOfScalarPos(u8, text, open, '>') orelse return null;
    const path = text[open + 1 .. close];
    return if (std.mem.startsWith(u8, path, "/")) path else null;
}

/// `path` from `directory`, empty for the directory itself; null when it is not under it.
fn under(path: []const u8, directory: []const u8) ?[]const u8 {
    const top = std.mem.trimRight(u8, directory, "/");
    if (!std.mem.startsWith(u8, path, top)) return null;
    if (path.len == top.len) return "";
    return if (path[top.len] == '/') path[top.len + 1 ..] else null;
}

/// What the traced question consumed: `{"consumed", "installed"}` or `{"not_shared"}`.
pub fn fromTrace(arena: Allocator, root: []const u8, trace: []const u8, bound: []const u8) ![]const u8 {
    var reading: Reading = .{ .arena = arena, .root = std.mem.trimRight(u8, root, "/"), .bound = bound };
    var lines = std.mem.tokenizeScalar(u8, trace, '\n');
    while (lines.next()) |text| try reading.line(text);
    if (reading.alive.count() > 0) reading.refuse("a thread or process still alive");
    if (reading.first == null) reading.refuse("no file trace");
    if (reading.refused) |reason| return std.json.Stringify.valueAlloc(arena, .{ .not_shared = reason }, .{});
    var consumed: std.ArrayList(Dependency) = .empty;
    for (reading.seen.keys(), reading.seen.values()) |slot, digest| try consumed.append(arena, .{ .slot = slot, .digest = digest });
    return std.json.Stringify.valueAlloc(arena, .{ .consumed = consumed.items, .installed = reading.installed.keys() }, .{});
}

fn expect(trace: []const u8, wanted: []const u8) !void {
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const got = try fromTrace(arena.allocator(), "/nowhere/p", trace, "/usr\n");
    try std.testing.expect(std.mem.indexOf(u8, got, wanted) != null);
}

test "A path looked for and absent is consumed as absent" {
    try expect("7 openat(AT_FDCWD</nowhere/p>, \"a.py\", O_RDONLY) = -1 ENOENT (No such file)\n", "{\"slot\":\"file:a.py\",\"digest\":null}");
}

test "A network or a service the run did not start means the answer is not shared" {
    try expect("7 connect(3<socket:[1]>, {sa_family=AF_INET, sin_port=htons(80)}, 16) = 0\n", "{\"not_shared\":\"network\"}");
}

test "A thread or process still alive when the answer closes means the answer is not shared; B12" {
    try expect("7 clone3({flags=CLONE_VM}, 88 <unfinished ...>\n7 <... clone3 resumed>) = 8\n", "still alive");
}

test "A subprocess also reads environment unseen, so its answer is not shared" {
    try expect("7 clone(flags=SIGCHLD) = 8\n8 execve(\"/usr/bin/env\", [\"env\"], 0x1 /* 9 vars */) = 0\n8 +++ exited with 0 +++\n", "subprocess environment");
}

test "A file outside the root that the question did not create means the answer is not shared" {
    try expect("7 openat(AT_FDCWD</nowhere/p>, \"/etc2/x\", O_RDONLY) = 3</etc2/x>\n", "a file outside the root");
    try expect("7 openat(AT_FDCWD</nowhere/p>, \"/t/x\", O_WRONLY|O_CREAT|O_TRUNC, 0666) = 3</t/x>\n7 stat(\"/t/x\", {}) = 0\n", "\"consumed\":[]");
}

fn readingOf(arena: Allocator, tmp: std.testing.TmpDir, trace: []const u8) ![]const u8 {
    var buffer: [std.fs.max_path_bytes]u8 = undefined;
    const top = try tmp.dir.realpath(".", &buffer);
    return fromTrace(arena, top, try std.mem.replaceOwned(u8, arena, trace, "$R", top), "");
}

test "A directory listing is consumed precisely, so a new file or override changes it; B2" {
    var tmp = std.testing.tmpDir(.{ .iterate = true });
    defer tmp.cleanup();
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const trace = "7 getdents64(3<$R>, 0x1 /* 2 entries */, 32768) = 48\n";
    const before = try readingOf(arena.allocator(), tmp, trace);
    try tmp.dir.writeFile(.{ .sub_path = "conftest.py", .data = "" });
    const after = try readingOf(arena.allocator(), tmp, trace);
    try std.testing.expect(std.mem.indexOf(u8, before, "listing:.") != null);
    try std.testing.expect(!std.mem.eql(u8, before, after));
}

test "A stat of a file's size consumes that file's content; B6" {
    var tmp = std.testing.tmpDir(.{ .iterate = true });
    defer tmp.cleanup();
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    try tmp.dir.writeFile(.{ .sub_path = "a.txt", .data = "abc" });
    const got = try readingOf(arena.allocator(), tmp, "7 newfstatat(AT_FDCWD<$R>, \"a.txt\", {st_size=3}, 0) = 0\n");
    try std.testing.expect(std.mem.indexOf(u8, got, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") != null);
}

test "Files read by a subprocess or thread are consumed precisely; B3 B4" {
    try expect("7 clone(flags=SIGCHLD) = 8\n8 openat(AT_FDCWD</nowhere/p>, \"b\", O_RDONLY <unfinished ...>\n8 <... openat resumed>) = -1 ENOENT (x)\n8 +++ exited with 0 +++\n", "file:b");
}

test "If something consumed cannot be observed reliably, the answer is not shared and the question is asked every time" {
    try expect("", "{\"not_shared\":\"no file trace\"}");
    // A pipe asked about by its descriptor is no name at all.
    try expect("7 newfstatat(1<pipe:[5]>, \"\", {st_mode=S_IFIFO}, AT_EMPTY_PATH) = 0\n", "\"consumed\":[]");
}
