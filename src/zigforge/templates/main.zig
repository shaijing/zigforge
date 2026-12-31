const py = @import("py");
const Object = [*c]py.PyObject;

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

export fn PyInit__native() callconv(.c) Object {
    const result = py.PyModule_Create2(&module, py.PYTHON_API_VERSION);
    if (result == null) return null;
    // hello() shares no mutable state. Review this declaration when adding methods.
    if (@hasDecl(py, "Py_GIL_DISABLED") and py.PyUnstable_Module_SetGIL(result, py.Py_MOD_GIL_NOT_USED) != 0) {
        py.Py_DecRef(result);
        return null;
    }
    return result;
}
