const py = @import("py");
const core = @import("core.zig");
const Object = @typeInfo(@TypeOf(py.PyLong_FromUnsignedLong)).@"fn".return_type.?;

fn digitSum(_: Object, arg: Object) callconv(.c) Object {
    const value = py.PyLong_AsUnsignedLongLong(arg);
    // The maximum u64 is also a valid input. Check the Python error indicator.
    if (py.PyErr_Occurred() != null) return null;
    return py.PyLong_FromUnsignedLong(core.digitSum(value));
}

var methods = [_]py.PyMethodDef{
    .{ .ml_name = "digit_sum", .ml_meth = digitSum, .ml_flags = py.METH_O, .ml_doc = "Sum the decimal digits of an unsigned 64-bit integer." },
    .{},
};

var module = py.PyModuleDef{
    .m_base = py.module_head,
    .m_name = "_native",
    .m_size = 0,
    .m_methods = &methods,
};

export fn PyInit__native() callconv(.c) Object {
    return py.PyModule_Create2(&module, py.PYTHON_ABI_VERSION);
}
