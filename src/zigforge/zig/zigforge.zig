//! CPython extension support for Zig 0.17.1 build scripts.
const std = @import("std");

pub const Options = struct {
    /// Leaf module name, matching PyInit_<name>.
    name: []const u8 = "_native",
    root_source_file: std.Build.LazyPath,
    target: ?std.Build.ResolvedTarget = null,
    optimize: ?std.builtin.Optimize = null,
    /// Extra C declarations to translate after Python.h.
    extra_header: []const u8 = "",
    step_name: []const u8 = "extension",
};

pub const Extension = struct {
    lib: *std.Build.Step.Compile,
    filename: []const u8,
    step_name: []const u8,
    python: []const u8,
};

/// Supply the py import, ABI-specific filename and platform linker settings.
/// Pass target and optimize explicitly if the build already parsed them.
pub fn addExtension(b: *std.Build, options: Options) Extension {
    const target = options.target orelse b.standardTargetOptions(.{});
    const optimize = options.optimize orelse b.standardOptimizeOption(.{});
    const python = b.option([]const u8, "python", "CPython executable") orelse "python";
    const limited = b.option([]const u8, "limited-api", "Py_LIMITED_API hex value");
    const threaded_abi = b.option(bool, "abi3t", "Target the opaque Stable ABI") orelse false;
    const config = b.run(&.{
        python, "-I", "-c",
        \\import os, sys, sysconfig
        \\if sys.implementation.name != "cpython" or sys.version_info < (3, 10):
        \\    sys.exit("ZigForge requires CPython 3.10 or newer")
        \\print(sysconfig.get_path("include"))
        \\print(sysconfig.get_path("platinclude"))
        \\abi = "t" if sysconfig.get_config_var("Py_GIL_DISABLED") else ""
        \\print(os.path.join(sys.base_prefix, "libs", f"python{sys.version_info.major}{sys.version_info.minor}{abi}.lib"))
        \\print(abi or "standard")
        \\print(sysconfig.get_config_var("EXT_SUFFIX"))
    });
    var lines = std.mem.tokenizeAny(u8, config, "\r\n");
    const include = lines.next().?;
    const platinclude = lines.next().?;
    const import_lib = lines.next().?;
    const free_threaded = std.mem.eql(u8, lines.next().?, "t");
    const stable_suffix = if (target.result.os.tag == .windows) ".pyd" else if (threaded_abi) ".abi3t.so" else ".abi3.so";
    const suffix = b.option([]const u8, "extension-suffix", "CPython extension suffix") orelse if (limited != null) stable_suffix else lines.next().?;
    const header = b.addWriteFiles().add("py.h", b.fmt("{s}\n{s}\n", .{
        \\// Use one alignment specifier for CPython 3.15t in translate-c.
        \\#define _Py_ALIGNED_DEF(N, T) _Alignas(_Alignof(T) > (N) ? _Alignof(T) : (N)) T
        \\#include <stddef.h>
        \\#include <Python.h>
        \\#ifdef Py_TARGET_ABI3T
        \\PyABIInfo_VAR(zigforge_abi);
        \\static inline PySlot zigforge_slot(uint16_t id, void *ptr) {
        \\    PySlot result = PySlot_PTR_STATIC(id, ptr);
        \\    return result;
        \\}
        \\#else
        \\static const PyModuleDef_Base module_head = PyModuleDef_HEAD_INIT;
        \\#endif
        ,
        options.extra_header,
    }));
    const py = b.addTranslateC(.{ .root_source_file = header, .target = target, .optimize = optimize });
    if (limited) |value| {
        py.defineCMacro("Py_LIMITED_API", value);
        if (threaded_abi) py.defineCMacro("Py_TARGET_ABI3T", value);
    }
    if (target.result.os.tag == .macos) py.defineCMacro("_Py_USE_GCC_BUILTIN_ATOMICS", "1");
    if (free_threaded) py.defineCMacro("Py_GIL_DISABLED", "1");
    if (b.option([]const u8, "python-include", "Target CPython headers")) |path| {
        py.addIncludePath(.{ .cwd_relative = path });
    } else {
        py.addIncludePath(.{ .cwd_relative = include });
        if (!std.mem.eql(u8, include, platinclude)) py.addIncludePath(.{ .cwd_relative = platinclude });
    }
    const root = b.createModule(.{
        .root_source_file = options.root_source_file,
        .target = target,
        .optimize = optimize,
        .link_libc = true,
        .strip = b.option(bool, "strip", "Strip debug information and local symbols"),
    });
    root.addImport("py", py.createModule());
    if (target.result.os.tag == .windows) {
        const library = if (limited != null)
            b.pathJoin(&.{ std.fs.path.dirname(import_lib).?, if (threaded_abi) "python3t.lib" else "python3.lib" })
        else
            import_lib;
        const path = b.option([]const u8, "python-lib", "Target CPython import library") orelse library;
        root.addObjectFile(.{ .cwd_relative = path });
    }
    const lib = b.addLibrary(.{ .linkage = .dynamic, .name = options.name, .root_module = root });
    lib.linker_allow_shlib_undefined = target.result.os.tag != .windows;
    return .{
        .lib = lib,
        .filename = b.fmt("{s}{s}", .{ options.name, suffix }),
        .step_name = options.step_name,
        .python = python,
    };
}

/// Both the named step and plain zig build install into the selected prefix.
pub fn installExtension(b: *std.Build, extension: Extension) void {
    const install = b.addInstallFile(extension.lib.getEmittedBin(), extension.filename);
    if (!std.mem.eql(u8, extension.step_name, "install")) {
        b.step(extension.step_name, "Install the CPython extension").dependOn(&install.step);
    }
    b.getInstallStep().dependOn(&install.step);
}
