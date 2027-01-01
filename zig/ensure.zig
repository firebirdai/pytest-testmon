//! A project read once, streaming, into a root and goals; then the facts under the ids the server lacks.

const std = @import("std");
const Allocator = std.mem.Allocator;
const facts = @import("facts.zig");
const Id = facts.Id;

/// Entries in a group before it is paged by the digits of each role's SHA-256.
const page_size = 256;

const Held = struct { bytes: []const u8, below: []const Id, height: u8 };
const Member = struct { role: []const u8, target: Id, address: Id, height: u8 };

/// One fact per file, directory, page and goal: names and ids, never file contents.
pub const Walk = struct {
    arena: std.heap.ArenaAllocator,
    held: std.AutoHashMapUnmanaged(Id, Held) = .empty,
    root: Id = undefined,
    goals: Id = undefined,

    pub fn init(gpa: Allocator, directory: []const u8, test_files: []const u8, ignored: []const u8) !*Walk {
        const self = try gpa.create(Walk);
        errdefer gpa.destroy(self);
        self.* = .{ .arena = .init(gpa) };
        errdefer self.arena.deinit();
        const arena = self.arena.allocator();

        var left_out: std.StringHashMapUnmanaged(void) = .empty;
        var lines = std.mem.tokenizeScalar(u8, ignored, '\n');
        while (lines.next()) |line| try left_out.put(arena, std.mem.trimRight(u8, line, "/"), {});

        var inputs: std.ArrayList(Member) = .empty;
        var dir = try std.fs.cwd().openDir(directory, .{ .iterate = true });
        defer dir.close();
        try self.walk(dir, ".", &left_out, &inputs);
        self.root = try self.group("input", inputs.items);

        var goals: std.ArrayList(Member) = .empty;
        var files = std.mem.tokenizeScalar(u8, test_files, '\n');
        while (files.next()) |file| {
            var none = [_]facts.Edge{};
            const id = try self.hold(try facts.fact(arena, "question", .{
                .outputs = .{ .goals = "question-group" },
                .parameters = .{ .file = file },
                .phase = "discovery",
                .rule = "testtorrent.discover",
                .ruleVersion = "1",
            }, &none), &.{}, 0);
            try goals.append(arena, member(try arena.dupe(u8, &id), id, 0));
        }
        self.goals = try self.group("goals", goals.items);
        return self;
    }

    pub fn deinit(self: *Walk, gpa: Allocator) void {
        self.arena.deinit();
        gpa.destroy(self);
    }

    fn member(role: []const u8, target: Id, height: u8) Member {
        return .{ .role = role, .target = target, .address = facts.hex(role), .height = height };
    }

    fn hold(self: *Walk, named: facts.Named, below: []const Id, height: u8) !Id {
        try self.held.put(self.arena.allocator(), named.id, .{ .bytes = named.bytes, .below = below, .height = height });
        return named.id;
    }

    fn input(self: *Walk, inputs: *std.ArrayList(Member), slot: []const u8, kind: []const u8, digest: ?Id) !void {
        const arena = self.arena.allocator();
        var none = [_]facts.Edge{};
        const named = try facts.fact(arena, "input", .{
            .digest = if (digest) |*d| @as(?[]const u8, d) else null,
            .presence = if (digest == null) "withheld" else "present",
            .slot = slot,
            .type = kind,
        }, &none);
        try inputs.append(arena, member(slot, try self.hold(named, &.{}, 0), 0));
    }

    fn walk(self: *Walk, dir: std.fs.Dir, path: []const u8, left_out: *const std.StringHashMapUnmanaged(void), inputs: *std.ArrayList(Member)) !void {
        const arena = self.arena.allocator();
        var names: std.ArrayList([]const u8) = .empty;
        var entries = dir.iterate();
        while (try entries.next()) |entry| {
            if (skipped(entry.name)) continue;
            const here = if (std.mem.eql(u8, path, ".")) try arena.dupe(u8, entry.name) else try std.fs.path.join(arena, &.{ path, entry.name });
            const is_dir = entry.kind == .directory;
            try names.append(arena, try std.fmt.allocPrint(arena, "{s}{s}", .{ entry.name, if (is_dir) "/" else "" }));
            if (is_dir) {
                if (left_out.contains(here)) {
                    try self.input(inputs, try std.fmt.allocPrint(arena, "listing:{s}", .{here}), "directory", null);
                    continue;
                }
                var child = try dir.openDir(entry.name, .{ .iterate = true });
                defer child.close();
                try self.walk(child, here, left_out, inputs);
            } else {
                const digest: ?Id = if (left_out.contains(here)) null else fileDigest(dir, entry.name);
                try self.input(inputs, try std.fmt.allocPrint(arena, "file:{s}", .{here}), "file", digest);
            }
        }
        try self.input(inputs, try std.fmt.allocPrint(arena, "listing:{s}", .{path}), "directory", try listingDigest(arena, names.items));
    }

    fn group(self: *Walk, purpose: []const u8, members: []Member) !Id {
        return (try self.paged(purpose, members, 0)).target;
    }

    fn paged(self: *Walk, purpose: []const u8, members: []Member, depth: usize) !Member {
        const arena = self.arena.allocator();
        var edges: std.ArrayList(facts.Edge) = .empty;
        var below: std.ArrayList(Id) = .empty;
        var height: u8 = 0;
        if (members.len <= page_size) {
            for (members) |*each| {
                try edges.append(arena, .{ .role = each.role, .target = try arena.dupe(u8, &each.target) });
                try below.append(arena, each.target);
                height = @max(height, each.height + 1);
            }
        } else {
            var pages: [16]std.ArrayList(Member) = @splat(.empty);
            for (members) |each| try pages[try std.fmt.charToDigit(each.address[depth], 16)].append(arena, each);
            for (pages, 0..) |page, digit| {
                if (page.items.len == 0) continue;
                const page_fact = try self.paged("page", page.items, depth + 1);
                const role = try std.fmt.allocPrint(arena, "page:{x}", .{digit});
                try edges.append(arena, .{ .role = role, .target = try arena.dupe(u8, &page_fact.target) });
                try below.append(arena, page_fact.target);
                height = @max(height, page_fact.height + 1);
            }
        }
        const named = try facts.fact(arena, "group", .{ .count = members.len, .purpose = purpose }, edges.items);
        return member("", try self.hold(named, below.items, height), height);
    }

    fn find(self: *const Walk, line: []const u8) !Held {
        if (line.len != 64) return error.UnknownFact;
        return self.held.get(line[0..64].*) orelse error.UnknownFact;
    }

    /// The children of each needed id, one per line.
    pub fn children(self: *const Walk, arena: Allocator, need: []const u8) ![]const u8 {
        var out: std.ArrayList(u8) = .empty;
        var lines = std.mem.tokenizeScalar(u8, need, '\n');
        while (lines.next()) |line| for ((try self.find(line)).below) |child| {
            try out.appendSlice(arena, &child);
            try out.append(arena, '\n');
        };
        return out.items;
    }

    /// The needed facts as they travel, one per line, every child before its parent.
    pub fn send(self: *const Walk, arena: Allocator, need: []const u8) ![]const u8 {
        const One = struct {
            id: Id,
            held: Held,
            fn lower(_: void, a: @This(), b: @This()) bool {
                return if (a.held.height == b.held.height) facts.less({}, &a.id, &b.id) else a.held.height < b.held.height;
            }
        };
        var asked: std.ArrayList(One) = .empty;
        var lines = std.mem.tokenizeScalar(u8, need, '\n');
        while (lines.next()) |line| try asked.append(arena, .{ .held = try self.find(line), .id = line[0..64].* });
        std.mem.sort(One, asked.items, {}, One.lower);
        var out: std.ArrayList(u8) = .empty;
        for (asked.items, 0..) |one, i| {
            if (i != 0 and std.mem.eql(u8, &one.id, &asked.items[i - 1].id)) continue;
            try out.appendSlice(arena, try facts.travel(arena, .{ .id = one.id, .bytes = one.held.bytes }));
            try out.append(arena, '\n');
        }
        return out.items;
    }
};

/// Never part of a root: version control's own directory, the interpreter's compiled files and pytest's cache.
pub fn skipped(entry: []const u8) bool {
    return std.mem.eql(u8, entry, ".git") or std.mem.eql(u8, entry, "__pycache__") or std.mem.eql(u8, entry, ".pytest_cache");
}

/// SHA-256 of a file's bytes, read in pieces; null when it cannot be read as a file.
pub fn fileDigest(dir: std.fs.Dir, path: []const u8) ?Id {
    var file = dir.openFile(path, .{}) catch return null;
    defer file.close();
    var hash = std.crypto.hash.sha2.Sha256.init(.{});
    var buffer: [64 * 1024]u8 = undefined;
    while (true) {
        const read = file.read(&buffer) catch return null;
        if (read == 0) break;
        hash.update(buffer[0..read]);
    }
    return std.fmt.bytesToHex(hash.finalResult(), .lower);
}

/// SHA-256 of the canonical JSON of the sorted entry names, a directory's ending in `/`.
pub fn listingDigest(arena: Allocator, names: [][]const u8) !Id {
    std.mem.sort([]const u8, names, {}, facts.less);
    return facts.hex(try std.json.Stringify.valueAlloc(arena, names, .{}));
}

fn testWalk(tmp: std.testing.TmpDir, test_files: []const u8, ignored: []const u8) !*Walk {
    var buffer: [std.fs.max_path_bytes]u8 = undefined;
    return Walk.init(std.testing.allocator, try tmp.dir.realpath(".", &buffer), test_files, ignored);
}

test "The ensure step asks about the root id, walks down only under missing ids and sends missing facts children first" {
    var tmp = std.testing.tmpDir(.{ .iterate = true });
    defer tmp.cleanup();
    try tmp.dir.writeFile(.{ .sub_path = "test_a.py", .data = "x" });
    const walk = try testWalk(tmp, "test_a.py\n", "");
    defer walk.deinit(std.testing.allocator);
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const below = try walk.children(arena.allocator(), &walk.root);
    try std.testing.expectEqual(2 * 65, below.len);
    const need = try std.mem.concat(arena.allocator(), u8, &.{ &walk.root, "\n", below });
    const sent = try walk.send(arena.allocator(), need);
    const last = std.mem.lastIndexOf(u8, sent, "{\"id\":").?;
    try std.testing.expect(std.mem.indexOf(u8, sent[last..], &walk.root) != null);
}

test "The root leaves .git out and marks what version control ignores as withheld" {
    var tmp = std.testing.tmpDir(.{ .iterate = true });
    defer tmp.cleanup();
    try tmp.dir.makeDir(".git");
    try tmp.dir.writeFile(.{ .sub_path = ".env", .data = "secret" });
    const walk = try testWalk(tmp, "", ".env\n");
    defer walk.deinit(std.testing.allocator);
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const sent = try walk.send(arena.allocator(), try walk.children(arena.allocator(), &walk.root));
    try std.testing.expect(std.mem.indexOf(u8, sent, "\"presence\":\"withheld\",\"slot\":\"file:.env\"") != null);
    try std.testing.expect(std.mem.indexOf(u8, sent, ".git") == null);
}

fn everything(arena: Allocator, walk: *const Walk, top: Id) ![]const u8 {
    var all: std.ArrayList(u8) = .empty;
    var level: []const u8 = try std.fmt.allocPrint(arena, "{s}\n", .{&top});
    while (level.len > 0) : (level = try walk.children(arena, level)) try all.appendSlice(arena, level);
    return walk.send(arena, all.items);
}

test "The goals are one discovery question per test file" {
    var tmp = std.testing.tmpDir(.{ .iterate = true });
    defer tmp.cleanup();
    const walk = try testWalk(tmp, "test_a.py\ntest_b.py\n", "");
    defer walk.deinit(std.testing.allocator);
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const sent = try everything(arena.allocator(), walk, walk.goals);
    try std.testing.expectEqual(2, std.mem.count(u8, sent, "\"rule\":\"testtorrent.discover\""));
}

test "The ensure step reads the project streaming and keeps no file contents; B17" {
    var tmp = std.testing.tmpDir(.{ .iterate = true });
    defer tmp.cleanup();
    try tmp.dir.writeFile(.{ .sub_path = "big", .data = "unmistakable" ** 20000 });
    const walk = try testWalk(tmp, "", "");
    defer walk.deinit(std.testing.allocator);
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const sent = try everything(arena.allocator(), walk, walk.root);
    try std.testing.expect(std.mem.indexOf(u8, sent, "unmistakable") == null);
    try std.testing.expect(sent.len < 1024);
}
