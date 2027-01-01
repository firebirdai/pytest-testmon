const std = @import("std");
const py = @import("./pydust.build.zig");

pub fn build(b: *std.Build) void {
    const test_step = b.step("test", "Run the Zig tests");
    const pydust = py.addPydust(b, .{ .test_step = test_step });
    _ = pydust.addPythonModule(.{
        .name = "testtorrent._native",
        .root_source_file = b.path("zig/native.zig"),
        .limited_api = true,
        .target = b.standardTargetOptionsQueryOnly(.{}),
        .optimize = b.standardOptimizeOption(.{}),
    });
}
