//! `testtorrent._native`: the Pydust module that gives facts, the walk and the trace reading to Python.

const std = @import("std");
const py = @import("pydust");
const facts = @import("facts.zig");
const ensure = @import("ensure.zig");
const consume = @import("consumed.zig");

const root = @This();
const gpa = std.heap.c_allocator;

fn raise(err: anyerror) py.PyError {
    return py.ValueError(root).raise(@errorName(err));
}

pub fn name(args: struct { fact: py.PyString }) !py.PyString {
    var arena: std.heap.ArenaAllocator = .init(gpa);
    defer arena.deinit();
    const out = facts.name(arena.allocator(), try args.fact.asSlice()) catch |err| return raise(err);
    return py.PyString.create(out);
}

pub fn consumed(args: struct { directory: py.PyString, trace: py.PyString, bound: py.PyString }) !py.PyString {
    var arena: std.heap.ArenaAllocator = .init(gpa);
    defer arena.deinit();
    // SHORTCUT: one question's trace is read whole, up to 256 MiB; stream it if a question outgrows that.
    const trace = std.fs.cwd().readFileAlloc(arena.allocator(), try args.trace.asSlice(), 256 << 20) catch |err| return raise(err);
    const out = consume.fromTrace(arena.allocator(), try args.directory.asSlice(), trace, try args.bound.asSlice()) catch |err| return raise(err);
    return py.PyString.create(out);
}

pub const Project = py.class(struct {
    const Self = @This();

    walk: ?*ensure.Walk,

    pub fn __init__(self: *Self, args: struct { directory: py.PyString, test_files: py.PyString, ignored: py.PyString }) !void {
        self.walk = null;
        self.walk = ensure.Walk.init(gpa, try args.directory.asSlice(), try args.test_files.asSlice(), try args.ignored.asSlice()) catch |err| return raise(err);
    }

    pub fn __del__(self: *Self) void {
        if (self.walk) |walk| walk.deinit(gpa);
    }

    pub fn root(self: *const Self) !py.PyString {
        return py.PyString.create(&(try held(self)).root);
    }

    pub fn goals(self: *const Self) !py.PyString {
        return py.PyString.create(&(try held(self)).goals);
    }

    pub fn children(self: *const Self, args: struct { need: py.PyString }) !py.PyString {
        var arena: std.heap.ArenaAllocator = .init(gpa);
        defer arena.deinit();
        const out = (try held(self)).children(arena.allocator(), try args.need.asSlice()) catch |err| return raise(err);
        return py.PyString.create(out);
    }

    pub fn facts(self: *const Self, args: struct { need: py.PyString }) !py.PyString {
        var arena: std.heap.ArenaAllocator = .init(gpa);
        defer arena.deinit();
        const out = (try held(self)).send(arena.allocator(), try args.need.asSlice()) catch |err| return raise(err);
        return py.PyString.create(out);
    }

    fn held(self: *const Self) !*ensure.Walk {
        return self.walk orelse raise(error.NotWalked);
    }
});

comptime {
    py.rootmodule(root);
}

test {
    _ = facts;
    _ = ensure;
    _ = consume;
}
