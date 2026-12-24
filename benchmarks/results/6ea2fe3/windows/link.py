from pathlib import Path
p=Path('benchmarks/build.rs')
s=p.read_text()
assert s.count('    sn.compile("sn_peer");')==1
p.write_bytes(s.replace('    sn.compile("sn_peer");','    sn.compile("sn_peer");\n    println!("cargo:rustc-link-lib=bcrypt");').encode())
p.write_bytes(p.read_bytes().replace(b'    .compile("rp_peer");',b'    .compile("rp_peer");\n    println!("cargo:rustc-link-lib=advapi32");'))
