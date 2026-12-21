# nanovna-h4-bootsel -- SD-card firmware selector for the NanoVNA-H4.
# Copyright (C) 2026 Damien (github.com/Damien0505)
#
# This program is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version.
#
# This program is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE.  See the GNU General Public License for more
# details.  You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""Build a FAT16 disk image in memory.

Just enough to give the emulated SD card a real filesystem for FatFs to walk:
one subdirectory level, 8.3 names, no LFN. Written from the FAT spec rather
than shelling out to mkfs, which does not exist on this host.
"""
import struct

SECTOR = 512


class Fat16:
    def __init__(self, size_mb=16, cluster_sectors=4, root_entries=512, label=b"NANOVNA    "):
        self.cs = cluster_sectors
        self.total_sectors = size_mb * 1024 * 1024 // SECTOR
        self.root_entries = root_entries
        self.label = label
        self.reserved = 1
        self.num_fats = 2

        # Cluster count decides FAT size, which decides where data starts, which
        # decides the cluster count. Iterate until it settles.
        fat_sectors = 1
        for _ in range(10):
            root_sectors = (root_entries * 32 + SECTOR - 1) // SECTOR
            data_start = self.reserved + self.num_fats * fat_sectors + root_sectors
            clusters = (self.total_sectors - data_start) // self.cs
            need = ((clusters + 2) * 2 + SECTOR - 1) // SECTOR
            if need == fat_sectors:
                break
            fat_sectors = need
        self.fat_sectors = fat_sectors
        self.root_sectors = (root_entries * 32 + SECTOR - 1) // SECTOR
        self.data_start = self.reserved + self.num_fats * fat_sectors + self.root_sectors
        self.clusters = (self.total_sectors - self.data_start) // self.cs
        if not (4085 < self.clusters < 65525):
            raise ValueError("cluster count %d is not FAT16" % self.clusters)

        self.img = bytearray(self.total_sectors * SECTOR)
        self.fat = [0] * (self.clusters + 2)
        self.fat[0] = 0xFFF8
        self.fat[1] = 0xFFFF
        self.next_free = 2
        self._write_boot()
        self.root = []            # list of 32-byte dir entries
        self.dirs = {}            # path -> (cluster, [entries])

    # ---------------------------------------------------------------- layout
    def _write_boot(self):
        b = bytearray(SECTOR)
        b[0:3] = b"\xEB\x3C\x90"
        b[3:11] = b"MSDOS5.0"
        struct.pack_into("<HBHBHHBHHHII", b, 11,
                         SECTOR,            # bytes per sector
                         self.cs,           # sectors per cluster
                         self.reserved,     # reserved sectors
                         self.num_fats,
                         self.root_entries,
                         self.total_sectors if self.total_sectors < 0x10000 else 0,
                         0xF8,              # media
                         self.fat_sectors,
                         63,                # sectors per track
                         255,               # heads
                         0,                 # hidden sectors
                         0 if self.total_sectors < 0x10000 else self.total_sectors)
        b[36] = 0x80                        # drive number
        b[38] = 0x29                        # extended boot signature
        b[39:43] = b"\x12\x34\x56\x78"      # volume id
        b[43:54] = self.label
        b[54:62] = b"FAT16   "
        b[510:512] = b"\x55\xAA"
        self.img[0:SECTOR] = b

    def _flush_fat(self):
        raw = bytearray()
        for v in self.fat:
            raw += struct.pack("<H", v)
        raw += b"\x00" * (self.fat_sectors * SECTOR - len(raw))
        for n in range(self.num_fats):
            off = (self.reserved + n * self.fat_sectors) * SECTOR
            self.img[off:off + len(raw)] = raw

    def _cluster_off(self, c):
        return (self.data_start + (c - 2) * self.cs) * SECTOR

    def _alloc_chain(self, nbytes):
        per = self.cs * SECTOR
        n = max(1, (nbytes + per - 1) // per)
        chain = []
        while len(chain) < n:
            if self.next_free >= len(self.fat):
                raise ValueError("disk full")
            if self.fat[self.next_free] == 0:
                chain.append(self.next_free)
            self.next_free += 1
        for i, c in enumerate(chain):
            self.fat[c] = 0xFFFF if i == len(chain) - 1 else chain[i + 1]
        return chain

    # ------------------------------------------------------------- entries
    @staticmethod
    def _name83(name):
        name = name.upper()
        if "." in name:
            stem, ext = name.rsplit(".", 1)
        else:
            stem, ext = name, ""
        if len(stem) > 8 or len(ext) > 3:
            raise ValueError("%r is not 8.3" % name)
        return (stem.ljust(8) + ext.ljust(3)).encode("ascii")

    def _entry(self, name, attr, cluster, size):
        e = bytearray(32)
        e[0:11] = self._name83(name)
        e[11] = attr
        struct.pack_into("<H", e, 22, 0x6000)      # time
        struct.pack_into("<H", e, 24, 0x5081)      # date: 2020-04-01
        struct.pack_into("<H", e, 26, cluster)
        struct.pack_into("<I", e, 28, size)
        return bytes(e)

    def mkdir(self, name):
        """Create a directory in the root. Returns its path key."""
        c = self._alloc_chain(1)[0]
        off = self._cluster_off(c)
        # '.' and '..' ; '..' of a root child is cluster 0
        self.img[off:off + 32] = self._entry(".", 0x10, c, 0)
        self.img[off + 32:off + 64] = self._entry("..", 0x10, 0, 0)
        self.root.append(self._entry(name, 0x10, c, 0))
        self.dirs[name.upper()] = [c, 2]           # cluster, entries used
        return name.upper()

    def add_file(self, dirpath, name, data):
        chain = self._alloc_chain(len(data))
        per = self.cs * SECTOR
        for i, c in enumerate(chain):
            part = data[i * per:(i + 1) * per]
            off = self._cluster_off(c)
            self.img[off:off + len(part)] = part
        ent = self._entry(name, 0x20, chain[0], len(data))
        if dirpath is None:
            self.root.append(ent)
        else:
            c, used = self.dirs[dirpath]
            if (used + 1) * 32 > per:
                raise ValueError("directory cluster full; not implemented")
            off = self._cluster_off(c) + used * 32
            self.img[off:off + 32] = ent
            self.dirs[dirpath][1] = used + 1

    def finish(self):
        root_off = (self.reserved + self.num_fats * self.fat_sectors) * SECTOR
        blob = b"".join(self.root)
        if len(blob) > self.root_sectors * SECTOR:
            raise ValueError("root directory overflow")
        self.img[root_off:root_off + len(blob)] = blob
        self._flush_fat()
        return self.img

    def describe(self):
        return ("FAT16 %d sectors, %d-sector clusters, %d clusters, "
                "FAT %d sectors, data at sector %d"
                % (self.total_sectors, self.cs, self.clusters,
                   self.fat_sectors, self.data_start))
