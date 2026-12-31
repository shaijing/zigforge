//! Zig package entry point for @import("zigforge") in a dependent build.zig.
const std = @import("std");
const helper = @import("src/zigforge/zig/zigforge.zig");

pub const Options = helper.Options;
pub const Extension = helper.Extension;
pub const addExtension = helper.addExtension;
pub const installExtension = helper.installExtension;

pub fn build(_: *std.Build) void {}
