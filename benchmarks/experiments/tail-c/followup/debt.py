"""Derive bounded charges from the lend variant in the isolated source bundle."""
from pathlib import Path
import shutil
import sys


def bounded(source, kib=256):
    assert kib in (256, 512)
    def rep(a, b):
        nonlocal source
        assert source.count(a) == 1
        source = source.replace(a,b)

    rep('    used: u32,', '''    pages: u16,
    small_units: u16,''')
    rep('            used: 0,','''            pages: 0,
            small_units: 0,''')
    rep('    fn charge(&mut self, bytes: usize, next: usize) -> bool {', '''    const SMALL_BUDGET: usize = '''+str(kib)+''' * 1024;

    fn used(&self) -> usize {
        self.pages as usize * PAGE_SIZE + self.small_units as usize * crate::class::MIN
    }

    fn charge(&mut self, bytes: usize, next: usize) -> bool {''')
    rep('if self.used as usize + bytes > Self::TOTAL {', 'if self.used() + bytes > Self::TOTAL {')
    rep('''            if self.drained == 0 || next > BASE_DEPTH || next * bytes > OTHER_LIMIT {
                return false;
            }
        } else if next * bytes > Self::PER_BIN || self.drained & Self::bit(bytes) == 0 {
            return false;
        }
        self.used += bytes as u32;''','''            if self.drained == 0 || next > BASE_DEPTH || next * bytes > OTHER_LIMIT
                || self.small_units as usize * crate::class::MIN + bytes > Self::SMALL_BUDGET
            {
                return false;
            }
            self.small_units += (bytes / crate::class::MIN) as u16;
        } else {
            if next * bytes > Self::PER_BIN || self.drained & Self::bit(bytes) == 0 {
                return false;
            }
            self.pages += (bytes / PAGE_SIZE) as u16;
        }''')
    return source


if __name__ == '__main__':
    root = Path(sys.argv[1])
    for kib in (256, 512):
        path = root / ('debt' + str(kib))
        shutil.copytree(root/'lend', path)
        seg = path / 'crates/bomalloc-core/src/segment.rs'
        seg.write_text(bounded(seg.read_text(), kib))
