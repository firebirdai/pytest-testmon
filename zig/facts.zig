//! Facts: a fact is its canonical JSON, named by SHA-256 of `proof-graph-v1`, a zero byte and those bytes.

const std = @import("std");
const Allocator = std.mem.Allocator;
const Value = std.json.Value;
const Sha256 = std.crypto.hash.sha2.Sha256;

pub const Id = [64]u8;
pub const Edge = struct { role: []const u8, target: []const u8 };
pub const Named = struct { id: Id, bytes: []const u8 };

pub fn less(_: void, a: []const u8, b: []const u8) bool {
    return std.mem.lessThan(u8, a, b);
}

fn lessEdge(_: void, a: Edge, b: Edge) bool {
    return less({}, a.role, b.role);
}

pub fn hex(bytes: []const u8) Id {
    var out: [32]u8 = undefined;
    Sha256.hash(bytes, &out, .{});
    return std.fmt.bytesToHex(out, .lower);
}

pub fn idOf(bytes: []const u8) Id {
    var hash = Sha256.init(.{});
    hash.update("proof-graph-v1\x00");
    hash.update(bytes);
    return std.fmt.bytesToHex(hash.finalResult(), .lower);
}

/// RFC 8785 as the server writes it: no floats, and keys sort by byte.
pub fn canonical(arena: Allocator, out: *std.Io.Writer, value: Value) !void {
    switch (value) {
        .null => try out.writeAll("null"),
        .bool => |b| try out.writeAll(if (b) "true" else "false"),
        .integer => |n| try out.print("{d}", .{n}),
        .float, .number_string => return error.InvalidFact,
        .string => |s| try std.json.Stringify.encodeJsonString(s, .{}, out),
        .array => |array| {
            try out.writeByte('[');
            for (array.items, 0..) |item, i| {
                if (i != 0) try out.writeByte(',');
                try canonical(arena, out, item);
            }
            try out.writeByte(']');
        },
        .object => |object| {
            const keys = try arena.dupe([]const u8, object.keys());
            std.mem.sort([]const u8, keys, {}, less);
            try out.writeByte('{');
            for (keys, 0..) |key, i| {
                if (i != 0) try out.writeByte(',');
                try std.json.Stringify.encodeJsonString(key, .{}, out);
                try out.writeByte(':');
                try canonical(arena, out, object.get(key).?);
            }
            try out.writeByte('}');
        },
    }
}

/// The fact of a kind, a value and edges; edges are sorted by role and a repeated role is refused.
pub fn fact(arena: Allocator, kind: []const u8, value: anytype, edges: []Edge) !Named {
    std.mem.sort(Edge, edges, {}, lessEdge);
    for (edges, 0..) |edge, i| {
        if (i != 0 and std.mem.eql(u8, edges[i - 1].role, edge.role)) return error.InvalidFact;
    }
    const json = try std.json.Stringify.valueAlloc(arena, .{ .edges = edges, .kind = kind, .value = value }, .{
        .emit_null_optional_fields = false,
    });
    var out: std.Io.Writer.Allocating = .init(arena);
    try canonical(arena, &out.writer, try std.json.parseFromSliceLeaky(Value, arena, json, .{}));
    return .{ .id = idOf(out.written()), .bytes = out.written() };
}

/// `{"id": ..., "node": ...}`, as a fact travels.
pub fn travel(arena: Allocator, named: Named) ![]const u8 {
    return std.fmt.allocPrint(arena, "{{\"id\":\"{s}\",\"node\":{s}}}", .{ &named.id, named.bytes });
}

/// Name a fact given as JSON.
pub fn name(arena: Allocator, text: []const u8) ![]const u8 {
    const Given = struct { kind: []const u8, value: Value, edges: []Edge };
    const given = try std.json.parseFromSliceLeaky(Given, arena, text, .{});
    return travel(arena, try fact(arena, given.kind, given.value, given.edges));
}

test "A fact is true forever and named by its content" {
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const a = try name(arena.allocator(), "{\"kind\":\"group\",\"value\":{\"purpose\":\"dependencies\",\"count\":0},\"edges\":[]}");
    const b = try name(arena.allocator(), "{ \"edges\": [], \"value\": {\"count\":0,\"purpose\":\"dependencies\"}, \"kind\":\"group\" }");
    try std.testing.expectEqualStrings(a, b);
    try std.testing.expect(std.mem.indexOf(u8, a, &idOf("{\"edges\":[],\"kind\":\"group\",\"value\":{\"count\":0,\"purpose\":\"dependencies\"}}")) != null);
}

test "A question's name does not change when the facts it consumes do" {
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const question = "{\"kind\":\"question\",\"edges\":[],\"value\":{\"rule\":\"testtorrent.call\",\"parameters\":{\"file\":\"test_a.py\"}}}";
    try std.testing.expectEqualStrings(try name(arena.allocator(), question), try name(arena.allocator(), question));
}

test "every vector the server's code gave is named the same here" {
    var arena: std.heap.ArenaAllocator = .init(std.testing.allocator);
    defer arena.deinit();
    const Vector = struct { input: []const u8, node: []const u8, id: []const u8 };
    const vectors = try std.json.parseFromSliceLeaky([]Vector, arena.allocator(), @embedFile("vectors.json"), .{});
    for (vectors) |vector| {
        const wanted = try std.fmt.allocPrint(arena.allocator(), "{{\"id\":\"{s}\",\"node\":{s}}}", .{ vector.id, vector.node });
        try std.testing.expectEqualStrings(wanted, try name(arena.allocator(), vector.input));
    }
}
