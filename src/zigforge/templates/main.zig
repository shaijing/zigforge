const py = @import("py");
const Object = @typeInfo(@TypeOf(py.PyUnicode_FromString)).@"fn".return_type.?;

comptime {
    if (@hasDecl(py, "Py_TARGET_ABI3T")) {
        @export(&exportSlots, .{ .name = "PyModExport__native" });
    } else {
        @export(&init, .{ .name = "PyInit__native" });
    }
}

fn hello(_: Object, _: Object) callconv(.c) Object {
    return py.PyUnicode_FromString("Hello from Zig!");
}

var methods = [_]py.PyMethodDef{
    .{ .ml_name = "hello", .ml_meth = hello, .ml_flags = py.METH_NOARGS, .ml_doc = "Return a greeting." },
    .{},
};

var module = py.PyModuleDef{
    .m_base = py.module_head,
    .m_name = "_native",
    .m_size = 0,
    .m_methods = &methods,
};

fn init() callconv(.c) Object {
    const version = if (@hasDecl(py, "Py_LIMITED_API")) py.PYTHON_ABI_VERSION else py.PYTHON_API_VERSION;
    const result = py.PyModule_Create2(&module, version);
    if (result == null) return null;
    // hello() shares no mutable state. Review this declaration when adding methods.
    if (@hasDecl(py, "Py_GIL_DISABLED") and py.PyUnstable_Module_SetGIL(result, py.Py_MOD_GIL_NOT_USED) != 0) {
        py.Py_DecRef(result);
        return null;
    }
    return result;
}

// The opaque ABI uses the CPython 3.15 export hook instead of PyModuleDef.
fn exportSlots() callconv(.c) [*]py.PySlot {
    const slots = struct {
        var data = [_]py.PySlot{
            py.zigforge_slot(py.Py_mod_abi, &py.zigforge_abi),
            py.zigforge_slot(py.Py_mod_name, @ptrCast(@constCast("_native"))),
            py.zigforge_slot(py.Py_mod_methods, &methods),
            py.zigforge_slot(py.Py_mod_gil, py.Py_MOD_GIL_NOT_USED),
            .{},
        };
    };
    return &slots.data;
}
