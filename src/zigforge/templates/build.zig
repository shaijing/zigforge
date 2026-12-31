const std = @import("std");

pub fn build(b: *std.Build) void {
    const target = b.standardTargetOptions(.{});
    const optimize = b.standardOptimizeOption(.{});
    const python = b.option([]const u8, "python", "CPython executable") orelse "python";
    const suffix = b.option([]const u8, "extension-suffix", "CPython extension suffix") orelse
        @panic("Build this extension with zigforge");
    const config = b.run(&.{
        python, "-c",
        \\import os, sys, sysconfig
        \\print(sysconfig.get_path("include"))
        \\print(sysconfig.get_path("platinclude"))
        \\abi = "t" if sysconfig.get_config_var("Py_GIL_DISABLED") else ""
        \\print(os.path.join(sys.base_prefix, "libs", f"python{sys.version_info.major}{sys.version_info.minor}{abi}.lib"))
        \\print(abi or "standard")
    });
    var lines = std.mem.tokenizeAny(u8, config, "\r\n");
    const include = lines.next().?;
    const platinclude = lines.next().?;
    const import_lib = lines.next().?;
    const free_threaded = std.mem.eql(u8, lines.next().?, "t");
    const header = b.addWriteFiles().add("py.h",
        \\// Use one alignment specifier for CPython 3.15t in translate-c.
        \\#define _Py_ALIGNED_DEF(N, T) _Alignas(_Alignof(T) > (N) ? _Alignof(T) : (N)) T
        \\#include <Python.h>
        \\static const PyModuleDef_Base module_head = PyModuleDef_HEAD_INIT;
    );
    const py = b.addTranslateC(.{ .root_source_file = header, .target = target, .optimize = optimize });
    if (target.result.os.tag == .macos) py.defineCMacro("_Py_USE_GCC_BUILTIN_ATOMICS", "1");
    if (free_threaded) py.defineCMacro("Py_GIL_DISABLED", "1");
    if (b.option([]const u8, "python-include", "Target CPython headers")) |path| {
        py.addIncludePath(.{ .cwd_relative = path });
    } else {
        py.addIncludePath(.{ .cwd_relative = include });
        if (!std.mem.eql(u8, include, platinclude)) py.addIncludePath(.{ .cwd_relative = platinclude });
    }
    const root = b.createModule(.{
        .root_source_file = b.path("src/main.zig"),
        .target = target,
        .optimize = optimize,
        .link_libc = true,
    });
    root.addImport("py", py.createModule());
    if (target.result.os.tag == .windows) {
        const path = b.option([]const u8, "python-lib", "Target CPython import library") orelse import_lib;
        root.addObjectFile(.{ .cwd_relative = path });
    }
    const lib = b.addLibrary(.{ .linkage = .dynamic, .name = "_native", .root_module = root });
    lib.linker_allow_shlib_undefined = target.result.os.tag != .windows;
    const install = b.addInstallFile(lib.getEmittedBin(), b.fmt("_native{s}", .{suffix}));
    b.step("extension", "Install the CPython extension").dependOn(&install.step);
}
