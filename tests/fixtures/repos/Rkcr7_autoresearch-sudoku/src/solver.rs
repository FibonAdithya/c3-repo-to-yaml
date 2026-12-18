/// JCZSolve-based sudoku solver, ported from the Emerentius/sudoku crate.
/// Band-oriented data structure with locked candidates, naked singles,
/// bivalue guessing and MRV fallback.

// 27-bit masks
const NONE: u32 = 0;
const ALL: u32 = 0o777_777_777;
const LOW9: u32 = 0o000_000_777;

// ---------------------------------------------------------------------------
//  Lookup tables — copied exactly from the Emerentius reference
// ---------------------------------------------------------------------------

#[rustfmt::skip]
static SHRINK_MASK: [u32; 512] = [
    0, 1, 1, 1, 1, 1, 1, 1, 2, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 3, 3, 3, 3,
    2, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 3, 3, 3, 3,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    4, 5, 5, 5, 5, 5, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
    6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7, 6, 7, 7, 7, 7, 7, 7, 7,
];

#[rustfmt::skip]
static LC_SAME_BAND: [u32; 512] = [
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o007070700, 0o707070700, 0o007770700, 0o707770700,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o077070700, 0o777070700, 0o777770700, 0o777770700,
    0o000000000, 0o000000000, 0o007700070, 0o077700070, 0o000000000, 0o000000000, 0o007770070, 0o077770070,
    0o000000000, 0o000000000, 0o707700070, 0o777700070, 0o000000000, 0o000000000, 0o777770070, 0o777770070,
    0o000000000, 0o000000000, 0o007700770, 0o777700770, 0o007070770, 0o777070770, 0o007770770, 0o777770770,
    0o000000000, 0o000000000, 0o707700770, 0o777700770, 0o077070770, 0o777070770, 0o777770770, 0o777770770,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o070007700, 0o070707700, 0o770007700, 0o770707700,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o077007700, 0o777707700, 0o777007700, 0o777707700,
    0o000000000, 0o070700007, 0o000000000, 0o077700007, 0o000000000, 0o070707007, 0o000000000, 0o077707007,
    0o000000000, 0o070700707, 0o000000000, 0o777700707, 0o070007707, 0o070707707, 0o777007707, 0o777707707,
    0o000000000, 0o770700007, 0o000000000, 0o777700007, 0o000000000, 0o777707007, 0o000000000, 0o777707007,
    0o000000000, 0o770700707, 0o000000000, 0o777700707, 0o077007707, 0o777707707, 0o777007707, 0o777707707,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o070077700, 0o070777700, 0o770777700, 0o770777700,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o007077700, 0o707777700, 0o007777700, 0o707777700,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o077077700, 0o777777700, 0o777777700, 0o777777700,
    0o000000000, 0o070700077, 0o007700077, 0o077700077, 0o000000000, 0o070777077, 0o007777077, 0o077777077,
    0o000000000, 0o070700777, 0o707700777, 0o777700777, 0o070077777, 0o070777777, 0o777777777, 0o777777777,
    0o000000000, 0o770700777, 0o007700777, 0o777700777, 0o007077777, 0o777777777, 0o007777777, 0o777777777,
    0o000000000, 0o770700777, 0o707700777, 0o777700777, 0o077077777, 0o777777777, 0o777777777, 0o777777777,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o700007070, 0o700077070, 0o000000000, 0o000000000, 0o770007070, 0o770077070,
    0o000000000, 0o700070007, 0o000000000, 0o700077007, 0o000000000, 0o707070007, 0o000000000, 0o707077007,
    0o000000000, 0o700070077, 0o700007077, 0o700077077, 0o000000000, 0o777070077, 0o777007077, 0o777077077,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o707007070, 0o777077070, 0o000000000, 0o000000000, 0o777007070, 0o777077070,
    0o000000000, 0o770070007, 0o000000000, 0o777077007, 0o000000000, 0o777070007, 0o000000000, 0o777077007,
    0o000000000, 0o770070077, 0o707007077, 0o777077077, 0o000000000, 0o777070077, 0o777007077, 0o777077077,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o700707070, 0o700777070, 0o000000000, 0o000000000, 0o770777070, 0o770777070,
    0o000000000, 0o700070707, 0o000000000, 0o700777707, 0o007070707, 0o707070707, 0o007777707, 0o707777707,
    0o000000000, 0o700070777, 0o700707777, 0o700777777, 0o077070777, 0o777070777, 0o777777777, 0o777777777,
    0o000000000, 0o000000000, 0o007707070, 0o077777070, 0o000000000, 0o000000000, 0o007777070, 0o077777070,
    0o000000000, 0o000000000, 0o707707070, 0o777777070, 0o000000000, 0o000000000, 0o777777070, 0o777777070,
    0o000000000, 0o770070777, 0o007707777, 0o777777777, 0o007070777, 0o777070777, 0o007777777, 0o777777777,
    0o000000000, 0o770070777, 0o707707777, 0o777777777, 0o077070777, 0o777070777, 0o777777777, 0o777777777,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o700007770, 0o700777770, 0o070007770, 0o070777770, 0o770007770, 0o770777770,
    0o000000000, 0o700770007, 0o000000000, 0o700777007, 0o000000000, 0o707777007, 0o000000000, 0o707777007,
    0o000000000, 0o700770777, 0o700007777, 0o700777777, 0o077007777, 0o777777777, 0o777007777, 0o777777777,
    0o000000000, 0o070770007, 0o000000000, 0o077777007, 0o000000000, 0o070777007, 0o000000000, 0o077777007,
    0o000000000, 0o070770777, 0o707007777, 0o777777777, 0o070007777, 0o070777777, 0o777007777, 0o777777777,
    0o000000000, 0o770770007, 0o000000000, 0o777777007, 0o000000000, 0o777777007, 0o000000000, 0o777777007,
    0o000000000, 0o770770777, 0o707007777, 0o777777777, 0o077007777, 0o777777777, 0o777007777, 0o777777777,
    0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000, 0o000000000,
    0o000000000, 0o000000000, 0o700707770, 0o700777770, 0o070077770, 0o070777770, 0o770777770, 0o770777770,
    0o000000000, 0o700770707, 0o000000000, 0o700777707, 0o007077707, 0o707777707, 0o007777707, 0o707777707,
    0o000000000, 0o700770777, 0o700707777, 0o700777777, 0o077077777, 0o777777777, 0o777777777, 0o777777777,
    0o000000000, 0o070770077, 0o007707077, 0o077777077, 0o000000000, 0o070777077, 0o007777077, 0o077777077,
    0o000000000, 0o070770777, 0o707707777, 0o777777777, 0o070077777, 0o070777777, 0o777777777, 0o777777777,
    0o000000000, 0o770770777, 0o007707777, 0o777777777, 0o007077777, 0o777777777, 0o007777777, 0o777777777,
    0o000000000, 0o770770777, 0o707707777, 0o777777777, 0o077077777, 0o777777777, 0o777777777, 0o777777777,
];

#[rustfmt::skip]
static LC_NEIGHBOR: [u32; 512] = [
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o767767767, 0o766766766, 0o765765765, 0o767767767, 0o763763763, 0o767767767, 0o767767767, 0o767767767,
    0o757757757, 0o756756756, 0o755755755, 0o757757757, 0o753753753, 0o757757757, 0o757757757, 0o757757757,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o737737737, 0o736736736, 0o735735735, 0o737737737, 0o733733733, 0o737737737, 0o737737737, 0o737737737,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o677677677, 0o676676676, 0o675675675, 0o677677677, 0o673673673, 0o677677677, 0o677677677, 0o677677677,
    0o667667667, 0o666666666, 0o665665665, 0o667667667, 0o663663663, 0o667667667, 0o667667667, 0o667667667,
    0o657657657, 0o656656656, 0o655655655, 0o657657657, 0o653653653, 0o657657657, 0o657657657, 0o657657657,
    0o677677677, 0o676676676, 0o675675675, 0o677677677, 0o673673673, 0o677677677, 0o677677677, 0o677677677,
    0o637637637, 0o636636636, 0o635635635, 0o637637637, 0o633633633, 0o637637637, 0o637637637, 0o637637637,
    0o677677677, 0o676676676, 0o675675675, 0o677677677, 0o673673673, 0o677677677, 0o677677677, 0o677677677,
    0o677677677, 0o676676676, 0o675675675, 0o677677677, 0o673673673, 0o677677677, 0o677677677, 0o677677677,
    0o677677677, 0o676676676, 0o675675675, 0o677677677, 0o673673673, 0o677677677, 0o677677677, 0o677677677,
    0o577577577, 0o576576576, 0o575575575, 0o577577577, 0o573573573, 0o577577577, 0o577577577, 0o577577577,
    0o567567567, 0o566566566, 0o565565565, 0o567567567, 0o563563563, 0o567567567, 0o567567567, 0o567567567,
    0o557557557, 0o556556556, 0o555555555, 0o557557557, 0o553553553, 0o557557557, 0o557557557, 0o557557557,
    0o577577577, 0o576576576, 0o575575575, 0o577577577, 0o573573573, 0o577577577, 0o577577577, 0o577577577,
    0o537537537, 0o536536536, 0o535535535, 0o537537537, 0o533533533, 0o537537537, 0o537537537, 0o537537537,
    0o577577577, 0o576576576, 0o575575575, 0o577577577, 0o573573573, 0o577577577, 0o577577577, 0o577577577,
    0o577577577, 0o576576576, 0o575575575, 0o577577577, 0o573573573, 0o577577577, 0o577577577, 0o577577577,
    0o577577577, 0o576576576, 0o575575575, 0o577577577, 0o573573573, 0o577577577, 0o577577577, 0o577577577,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o767767767, 0o766766766, 0o765765765, 0o767767767, 0o763763763, 0o767767767, 0o767767767, 0o767767767,
    0o757757757, 0o756756756, 0o755755755, 0o757757757, 0o753753753, 0o757757757, 0o757757757, 0o757757757,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o737737737, 0o736736736, 0o735735735, 0o737737737, 0o733733733, 0o737737737, 0o737737737, 0o737737737,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o377377377, 0o376376376, 0o375375375, 0o377377377, 0o373373373, 0o377377377, 0o377377377, 0o377377377,
    0o367367367, 0o366366366, 0o365365365, 0o367367367, 0o363363363, 0o367367367, 0o367367367, 0o367367367,
    0o357357357, 0o356356356, 0o355355355, 0o357357357, 0o353353353, 0o357357357, 0o357357357, 0o357357357,
    0o377377377, 0o376376376, 0o375375375, 0o377377377, 0o373373373, 0o377377377, 0o377377377, 0o377377377,
    0o337337337, 0o336336336, 0o335335335, 0o337337337, 0o333333333, 0o337337337, 0o337337337, 0o337337337,
    0o377377377, 0o376376376, 0o375375375, 0o377377377, 0o373373373, 0o377377377, 0o377377377, 0o377377377,
    0o377377377, 0o376376376, 0o375375375, 0o377377377, 0o373373373, 0o377377377, 0o377377377, 0o377377377,
    0o377377377, 0o376376376, 0o375375375, 0o377377377, 0o373373373, 0o377377377, 0o377377377, 0o377377377,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o767767767, 0o766766766, 0o765765765, 0o767767767, 0o763763763, 0o767767767, 0o767767767, 0o767767767,
    0o757757757, 0o756756756, 0o755755755, 0o757757757, 0o753753753, 0o757757757, 0o757757757, 0o757757757,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o737737737, 0o736736736, 0o735735735, 0o737737737, 0o733733733, 0o737737737, 0o737737737, 0o737737737,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o767767767, 0o766766766, 0o765765765, 0o767767767, 0o763763763, 0o767767767, 0o767767767, 0o767767767,
    0o757757757, 0o756756756, 0o755755755, 0o757757757, 0o753753753, 0o757757757, 0o757757757, 0o757757757,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o737737737, 0o736736736, 0o735735735, 0o737737737, 0o733733733, 0o737737737, 0o737737737, 0o737737737,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o767767767, 0o766766766, 0o765765765, 0o767767767, 0o763763763, 0o767767767, 0o767767767, 0o767767767,
    0o757757757, 0o756756756, 0o755755755, 0o757757757, 0o753753753, 0o757757757, 0o757757757, 0o757757757,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o737737737, 0o736736736, 0o735735735, 0o737737737, 0o733733733, 0o737737737, 0o737737737, 0o737737737,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
    0o777777777, 0o776776776, 0o775775775, 0o777777777, 0o773773773, 0o777777777, 0o777777777, 0o777777777,
];

#[rustfmt::skip]
static LOCKED_MINIROWS: [u32; 512] = [
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o124, 0o124, 0o124, 0o124, 0o000, 0o000, 0o000, 0o000, 0o124, 0o124, 0o124, 0o124,
    0o000, 0o000, 0o142, 0o142, 0o000, 0o000, 0o142, 0o142, 0o000, 0o000, 0o142, 0o142, 0o000, 0o000, 0o142, 0o142,
    0o000, 0o000, 0o142, 0o142, 0o124, 0o124, 0o100, 0o100, 0o000, 0o000, 0o142, 0o142, 0o124, 0o124, 0o100, 0o100,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o214, 0o214, 0o214, 0o214,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o214, 0o214, 0o214, 0o214,
    0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o214, 0o200, 0o214, 0o200,
    0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o214, 0o200, 0o214, 0o200,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o214, 0o214, 0o214, 0o214,
    0o000, 0o000, 0o000, 0o000, 0o124, 0o124, 0o124, 0o124, 0o000, 0o000, 0o000, 0o000, 0o004, 0o004, 0o004, 0o004,
    0o000, 0o241, 0o142, 0o040, 0o000, 0o241, 0o142, 0o040, 0o000, 0o241, 0o142, 0o040, 0o214, 0o200, 0o000, 0o000,
    0o000, 0o241, 0o142, 0o040, 0o124, 0o000, 0o100, 0o000, 0o000, 0o241, 0o142, 0o040, 0o004, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o412, 0o412, 0o000, 0o000, 0o412, 0o412,
    0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o412, 0o400, 0o000, 0o421, 0o412, 0o400,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o412, 0o412, 0o000, 0o000, 0o412, 0o412,
    0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o412, 0o400, 0o000, 0o421, 0o412, 0o400,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o412, 0o412, 0o000, 0o000, 0o412, 0o412,
    0o000, 0o421, 0o000, 0o421, 0o124, 0o020, 0o124, 0o020, 0o000, 0o421, 0o412, 0o400, 0o124, 0o020, 0o000, 0o000,
    0o000, 0o000, 0o142, 0o142, 0o000, 0o000, 0o142, 0o142, 0o000, 0o000, 0o002, 0o002, 0o000, 0o000, 0o002, 0o002,
    0o000, 0o421, 0o142, 0o000, 0o124, 0o020, 0o100, 0o000, 0o000, 0o421, 0o002, 0o000, 0o124, 0o020, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o412, 0o412, 0o214, 0o214, 0o010, 0o010,
    0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o000, 0o421, 0o412, 0o400, 0o214, 0o000, 0o010, 0o000,
    0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o000, 0o241, 0o412, 0o000, 0o214, 0o200, 0o010, 0o000,
    0o000, 0o001, 0o000, 0o001, 0o000, 0o001, 0o000, 0o001, 0o000, 0o001, 0o412, 0o000, 0o214, 0o000, 0o010, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o412, 0o412, 0o214, 0o214, 0o010, 0o010,
    0o000, 0o421, 0o000, 0o421, 0o124, 0o020, 0o124, 0o020, 0o000, 0o421, 0o412, 0o400, 0o004, 0o000, 0o000, 0o000,
    0o000, 0o241, 0o142, 0o040, 0o000, 0o241, 0o142, 0o040, 0o000, 0o241, 0o002, 0o000, 0o214, 0o200, 0o000, 0o000,
    0o000, 0o001, 0o142, 0o000, 0o124, 0o000, 0o100, 0o000, 0o000, 0o001, 0o002, 0o000, 0o004, 0o000, 0o000, 0o000,
];

#[rustfmt::skip]
static COLUMN_SINGLE: [u32; 512] = [
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666,
    0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666,
    0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666,
    0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o777, 0o777, 0o666, 0o777, 0o666, 0o666, 0o666, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444, 0o000, 0o555, 0o555, 0o444, 0o555, 0o444, 0o444, 0o444,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o333, 0o333, 0o222, 0o333, 0o222, 0o222, 0o222, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
    0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000, 0o000, 0o111, 0o111, 0o000, 0o111, 0o000, 0o000, 0o000,
];

// Same-band self mask: for initial clue insertion
// Clears row and box neighbors of a solved cell in its band
#[rustfmt::skip]
static SELF_MASK: [u32; 81] = [
    0x37E3F001, 0x37E3F002, 0x37E3F004, 0x371F8E08, 0x371F8E10, 0x371F8E20, 0x30FC7E40, 0x30FC7E80, 0x30FC7F00,
    0x2FE003F8, 0x2FE005F8, 0x2FE009F8, 0x2F1C11C7, 0x2F1C21C7, 0x2F1C41C7, 0x28FC803F, 0x28FD003F, 0x28FE003F,
    0x1807F1F8, 0x180BF1F8, 0x1813F1F8, 0x18238FC7, 0x18438FC7, 0x18838FC7, 0x19007E3F, 0x1A007E3F, 0x1C007E3F,
    0x37E3F001, 0x37E3F002, 0x37E3F004, 0x371F8E08, 0x371F8E10, 0x371F8E20, 0x30FC7E40, 0x30FC7E80, 0x30FC7F00,
    0x2FE003F8, 0x2FE005F8, 0x2FE009F8, 0x2F1C11C7, 0x2F1C21C7, 0x2F1C41C7, 0x28FC803F, 0x28FD003F, 0x28FE003F,
    0x1807F1F8, 0x180BF1F8, 0x1813F1F8, 0x18238FC7, 0x18438FC7, 0x18838FC7, 0x19007E3F, 0x1A007E3F, 0x1C007E3F,
    0x37E3F001, 0x37E3F002, 0x37E3F004, 0x371F8E08, 0x371F8E10, 0x371F8E20, 0x30FC7E40, 0x30FC7E80, 0x30FC7F00,
    0x2FE003F8, 0x2FE005F8, 0x2FE009F8, 0x2F1C11C7, 0x2F1C21C7, 0x2F1C41C7, 0x28FC803F, 0x28FD003F, 0x28FE003F,
    0x1807F1F8, 0x180BF1F8, 0x1813F1F8, 0x18238FC7, 0x18438FC7, 0x18838FC7, 0x19007E3F, 0x1A007E3F, 0x1C007E3F,
];

// Neighbor subbands: for subband s, returns (ns1, ns2) — same digit, other two bands
#[rustfmt::skip]
static NEIGHBOR_SUBBANDS: [(usize, usize); 27] = [
    (1, 2), (2, 0), (0, 1),
    (4, 5), (5, 3), (3, 4),
    (7, 8), (8, 6), (6, 7),
    (10, 11), (11, 9), (9, 10),
    (13, 14), (14, 12), (12, 13),
    (16, 17), (17, 15), (15, 16),
    (19, 20), (20, 18), (18, 19),
    (22, 23), (23, 21), (21, 22),
    (25, 26), (26, 24), (24, 25),
];

// Row mask expansion: 3-bit row selector -> 27-bit mask
#[rustfmt::skip]
static ROW_MASK: [u32; 8] = [
    0o000000000, 0o000000777, 0o000777000, 0o000777777,
    0o777000000, 0o777000777, 0o777777000, 0o777777777,
];

// ---------------------------------------------------------------------------
//  Inline helpers
// ---------------------------------------------------------------------------

#[inline(always)]
fn shrink_mask(cell_mask: u32) -> u32 {
    unsafe { *SHRINK_MASK.get_unchecked(cell_mask as usize) }
}

#[inline(always)]
fn lc_same_band(shrink: u32) -> u32 {
    unsafe { *LC_SAME_BAND.get_unchecked(shrink as usize) }
}

#[inline(always)]
fn lc_neighbor(poss_cols: u32) -> u32 {
    unsafe { *LC_NEIGHBOR.get_unchecked(poss_cols as usize) }
}

#[inline(always)]
fn locked_minirows_lut(shrink: u32) -> u32 {
    unsafe { *LOCKED_MINIROWS.get_unchecked(shrink as usize) }
}

#[inline(always)]
fn column_single_lut(poss_cols: u32) -> u32 {
    unsafe { *COLUMN_SINGLE.get_unchecked(poss_cols as usize) }
}

#[inline(always)]
fn row_mask_expand(row_bits: u32) -> u32 {
    unsafe { *ROW_MASK.get_unchecked(row_bits as usize) }
}

#[inline(always)]
fn self_mask(cell: usize) -> u32 {
    unsafe { *SELF_MASK.get_unchecked(cell) }
}

#[inline(always)]
fn neighbor_subs(subband: usize) -> (usize, usize) {
    unsafe { *NEIGHBOR_SUBBANDS.get_unchecked(subband) }
}

// ---------------------------------------------------------------------------
//  Solver state
// ---------------------------------------------------------------------------

#[derive(Clone, Copy)]
#[repr(C)]
struct Solver {
    poss_cells: [u32; 27],       // 108 bytes — THE hot data
    prev_poss_cells: [u32; 27],  // 108 bytes — change detection
    unsolved_cells: [u32; 3],    // 12 bytes
    pairs: [u32; 3],             // 12 bytes
    // Total: 240 bytes
}

impl Solver {
    fn new() -> Self {
        Solver {
            poss_cells: [ALL; 27],
            prev_poss_cells: [0; 27],
            unsolved_cells: [ALL; 3],
            pairs: [0; 3],
        }
    }

    #[inline(always)]
    fn is_solved(&self) -> bool {
        self.unsolved_cells[0] == NONE
            && self.unsolved_cells[1] == NONE
            && self.unsolved_cells[2] == NONE
    }

    /// Initial clue insertion (SetSolvedDigit)
    #[inline(always)]
    fn insert_clue(&mut self, cell: u8, num: u8) -> bool {
        let band = (cell / 27) as usize;
        let subband = (num as usize - 1) * 3 + band;
        let cell_mask = 1u32 << (cell % 27);
        let ncm = !cell_mask;

        if unsafe { *self.poss_cells.get_unchecked(subband) } & cell_mask == NONE {
            return false;
        }

        unsafe { *self.unsolved_cells.get_unchecked_mut(band) &= ncm; }

        // Clear row+box neighbors in same band for this digit
        unsafe { *self.poss_cells.get_unchecked_mut(subband) &= self_mask(cell as usize); }

        // Clear column neighbors in other bands for this digit
        let nonconflicting_other = ALL ^ (0o_001_001_001 << (cell % 9));
        let (ns1, ns2) = neighbor_subs(subband);
        unsafe { *self.poss_cells.get_unchecked_mut(ns1) &= nonconflicting_other; }
        unsafe { *self.poss_cells.get_unchecked_mut(ns2) &= nonconflicting_other; }

        // Clear this cell for all other digits (unrolled)
        unsafe {
            *self.poss_cells.get_unchecked_mut(band) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 3) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 6) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 9) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 12) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 15) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 18) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 21) &= ncm;
            *self.poss_cells.get_unchecked_mut(band + 24) &= ncm;
            // Restore current digit
            *self.poss_cells.get_unchecked_mut(subband) |= cell_mask;
        }
        true
    }

    /// Insert candidate by mask during solving (SetSolvedMask)
    #[inline(always)]
    fn insert_candidate_by_mask(&mut self, subband: usize, mask: u32) {
        let band = subband % 3;
        let cell = band * 27 + mask.trailing_zeros() as usize;
        self.poss_cells[subband] &= self_mask(cell);
    }

    // -----------------------------------------------------------------------
    //  Locked candidates + update (THE hot path)
    // -----------------------------------------------------------------------
    #[inline(always)]
    fn update_subband(&mut self, subband: usize) -> bool {
        let old_pc = unsafe { *self.poss_cells.get_unchecked(subband) };

        // Locked candidates: shrink each row to 3-bit minirow presence
        let shrink = shrink_mask(old_pc & LOW9)
            | (shrink_mask((old_pc >> 9) & LOW9) << 3)
            | (shrink_mask(old_pc >> 18) << 6);
        let pc = old_pc & lc_same_band(shrink);
        if pc == NONE {
            return false;
        }
        unsafe { *self.prev_poss_cells.get_unchecked_mut(subband) = pc; }
        unsafe { *self.poss_cells.get_unchecked_mut(subband) = pc; }

        // Column-based locked candidates for neighbor bands
        let poss_cols = (pc | (pc >> 9) | (pc >> 18)) & LOW9;
        let nonconflicting_other = lc_neighbor(poss_cols);
        let (ns1, ns2) = neighbor_subs(subband);
        unsafe { *self.poss_cells.get_unchecked_mut(ns1) &= nonconflicting_other; }
        unsafe { *self.poss_cells.get_unchecked_mut(ns2) &= nonconflicting_other; }

        // Detect solved rows and clear from other digits (upwcl)
        let locked_cand_intersection =
            locked_minirows_lut(shrink) & column_single_lut(poss_cols);
        let solved_rows = shrink_mask(locked_cand_intersection);
        let solved_cells = row_mask_expand(solved_rows) & pc;

        let band = subband % 3;
        let nc = !solved_cells;
        unsafe { *self.unsolved_cells.get_unchecked_mut(band) &= nc; }
        // Unrolled UPWCL: clear solved cells from all 9 digit subbands in this band
        macro_rules! upwcl {
            ($sb:expr) => { if $sb != subband { unsafe { *self.poss_cells.get_unchecked_mut($sb) &= nc; } } };
        }
        upwcl!(band); upwcl!(band+3); upwcl!(band+6);
        upwcl!(band+9); upwcl!(band+12); upwcl!(band+15);
        upwcl!(band+18); upwcl!(band+21); upwcl!(band+24);

        true
    }

    #[inline(never)]
    fn find_locked_candidates_and_update(&mut self) -> bool {
        loop {
            let mut found_nothing = true;

            // Manually unrolled: check all 27 subbands
            macro_rules! check_subband {
                ($sb:expr) => {
                    if unsafe { *self.poss_cells.get_unchecked($sb) != *self.prev_poss_cells.get_unchecked($sb) } {
                        found_nothing = false;
                        if !self.update_subband($sb) {
                            return false;
                        }
                    }
                };
            }
            check_subband!(0);  check_subband!(1);  check_subband!(2);
            check_subband!(3);  check_subband!(4);  check_subband!(5);
            check_subband!(6);  check_subband!(7);  check_subband!(8);
            check_subband!(9);  check_subband!(10); check_subband!(11);
            check_subband!(12); check_subband!(13); check_subband!(14);
            check_subband!(15); check_subband!(16); check_subband!(17);
            check_subband!(18); check_subband!(19); check_subband!(20);
            check_subband!(21); check_subband!(22); check_subband!(23);
            check_subband!(24); check_subband!(25); check_subband!(26);

            if found_nothing {
                return true;
            }
        }
    }

    // -----------------------------------------------------------------------
    //  Naked singles (ApplySingleOrEmptyCells)
    // -----------------------------------------------------------------------
    #[inline(never)]
    fn find_naked_singles(&mut self) -> Result<bool, ()> {
        let mut single_applied = false;

        for band in 0..3 {
            let mut cells1 = NONE;
            let mut cells2 = NONE;
            let mut cells3 = NONE;

            // Unrolled 9-subband accumulation
            macro_rules! accum {
                ($sb:expr) => {
                    let bm = unsafe { *self.poss_cells.get_unchecked($sb) };
                    cells3 |= cells2 & bm;
                    cells2 |= cells1 & bm;
                    cells1 |= bm;
                };
            }
            accum!(band); accum!(band+3); accum!(band+6);
            accum!(band+9); accum!(band+12); accum!(band+15);
            accum!(band+18); accum!(band+21); accum!(band+24);

            // Every cell must have at least one candidate
            if cells1 != ALL {
                return Err(());
            }

            // Store bivalue cells
            self.pairs[band] = cells2 ^ cells3;

            // Newly solved singles (ignore already-solved cells)
            let singles = (cells1 ^ cells2) & self.unsolved_cells[band];

            let mut remaining = singles;
            while remaining != NONE {
                let cell_mask = remaining & remaining.wrapping_neg();
                remaining ^= cell_mask;
                single_applied = true;
                // Find which digit — scan with unsafe unchecked access
                let base = band;
                let mut sb = base;
                loop {
                    if unsafe { *self.poss_cells.get_unchecked(sb) } & cell_mask != NONE {
                        // Inline insert_candidate_by_mask for speed
                        let cell = band * 27 + cell_mask.trailing_zeros() as usize;
                        unsafe { *self.poss_cells.get_unchecked_mut(sb) &= self_mask(cell); }
                        break;
                    }
                    sb += 3;
                    if sb >= 27 { return Err(()); }
                }
            }
        }

        Ok(single_applied)
    }

    // -----------------------------------------------------------------------
    //  Main solve loop (FullUpdate)
    // -----------------------------------------------------------------------
    #[inline(never)]
    fn solve_loop(&mut self) -> bool {
        if self.find_naked_singles().is_err() {
            return false;
        }
        loop {
            if !self.find_locked_candidates_and_update() {
                return false;
            }
            match self.find_naked_singles() {
                Ok(true) => continue,
                Ok(false) => return true, // fixpoint or solved
                Err(()) => return false,
            }
        }
    }

    // -----------------------------------------------------------------------
    //  Guessing (bivalue first, then MRV)
    // -----------------------------------------------------------------------
    #[inline(never)]
    fn guess(&mut self) -> bool {
        if self.is_solved() {
            return true;
        }
        // Try bivalue cell first
        if let Some(solved) = self.guess_bivalue() {
            return solved;
        }
        // Fallback: pick cell with fewest candidates
        self.guess_some_cell()
    }

    fn guess_bivalue(&mut self) -> Option<bool> {
        for band in 0..3 {
            let pairs = self.pairs[band];
            if pairs == NONE {
                continue;
            }
            let cell_mask = pairs & pairs.wrapping_neg();

            let mut first = true;
            let mut subband = band;
            while subband < 27 {
                if self.poss_cells[subband] & cell_mask != NONE {
                    if first {
                        first = false;
                        let mut solver = *self;
                        solver.insert_candidate_by_mask(subband, cell_mask);
                        if solver.solve_loop() && solver.guess() {
                            *self = solver;
                            return Some(true);
                        }
                        self.poss_cells[subband] ^= cell_mask;
                    } else {
                        self.insert_candidate_by_mask(subband, cell_mask);
                        if self.solve_loop() && self.guess() {
                            return Some(true);
                        }
                        return Some(false);
                    }
                }
                subband += 3;
            }
            return Some(false);
        }
        None // no pairs found
    }

    fn guess_some_cell(&mut self) -> bool {
        let mut best_count = 10u32;
        let mut best_band = 0usize;
        let mut best_cell_mask = 0u32;

        for band in 0..3 {
            let unsolved = self.unsolved_cells[band];
            if unsolved == NONE {
                continue;
            }
            let one_unsolved = unsolved & unsolved.wrapping_neg();
            let mut n = 0u32;
            for d in 0..9 {
                if self.poss_cells[d * 3 + band] & one_unsolved != NONE {
                    n += 1;
                }
            }
            if n < best_count {
                best_count = n;
                best_band = band;
                best_cell_mask = one_unsolved;
                if n <= 2 {
                    break;
                }
            }
        }

        if best_cell_mask == 0 {
            return false;
        }

        let mut subband = best_band;
        while subband < 27 {
            if self.poss_cells[subband] & best_cell_mask != NONE {
                let mut solver = *self;
                solver.insert_candidate_by_mask(subband, best_cell_mask);
                if solver.solve_loop() && solver.guess() {
                    *self = solver;
                    return true;
                }
                self.poss_cells[subband] ^= best_cell_mask;
            }
            subband += 3;
        }
        false
    }

    /// Extract solution into flat 81-byte array
    fn extract_solution(&self) -> [u8; 81] {
        let mut result = [0u8; 81];
        for subband in 0..27 {
            let digit = (subband / 3) as u8 + 1;
            let base = (subband % 3) * 27;
            let mut mask = self.poss_cells[subband];
            while mask != NONE {
                let bit = mask & mask.wrapping_neg();
                mask ^= bit;
                let cell_in_band = bit.trailing_zeros() as usize;
                result[base + cell_in_band] = digit;
            }
        }
        result
    }
}

// ---------------------------------------------------------------------------
//  Public interface
// ---------------------------------------------------------------------------

pub fn solve(grid: &mut [[u8; 9]; 9]) -> bool {
    let mut solver = Solver::new();

    // Insert all clues
    for r in 0..9 {
        for c in 0..9 {
            let v = grid[r][c];
            if v != 0 {
                let cell = (r * 9 + c) as u8;
                if !solver.insert_clue(cell, v) {
                    return false;
                }
            }
        }
    }

    // Solve
    if !solver.solve_loop() { return false; }
    if !solver.is_solved() {
        if !solver.guess() { return false; }
    }

    // Extract solution back to grid
    let flat = solver.extract_solution();
    for r in 0..9 {
        for c in 0..9 {
            grid[r][c] = flat[r * 9 + c];
        }
    }
    true
}
