const std = @import("std");

pub fn digitSum(value: u64) u32 {
    var n = value;
    var sum: u32 = 0;
    while (n != 0) : (n /= 10) sum += @intCast(n % 10);
    return sum;
}

test "digit sum includes the uint64 endpoints" {
    try std.testing.expectEqual(0, digitSum(0));
    try std.testing.expectEqual(87, digitSum(std.math.maxInt(u64)));
}
