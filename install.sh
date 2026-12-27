#!/usr/bin/env sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
mkdir -p "$HOME/.local/bin"
chmod +x "$root/dps.py"
ln -sfn "$root/dps.py" "$HOME/.local/bin/dps"
python3 - "$HOME" <<'PY'
import pathlib, re, sys, shutil
home=pathlib.Path(sys.argv[1])
for name in ('.zsh_aliases','.zshrc','.bash_aliases','.bashrc'):
    p=home/name
    if not p.exists(): continue
    s=p.read_text()
    s2=re.sub(r"(?m)^\s*alias dps=.*$", "alias dps='$HOME/.local/bin/dps --sudo-proxy'",s)
    if s2!=s:
        backup=p.with_name(p.name+'.pre-dps')
        if not backup.exists(): shutil.copy2(p,backup)
        p.write_text(s2)
# Existing aliases are replaced; ensure interactive rc resolves the executable even if PATH lacks ~/.local/bin.
for name in ('.zshrc','.bashrc'):
    p=home/name
    if p.exists():
        s=p.read_text()
        marker='# DPS managed alias'
        if marker not in s:
            backup=p.with_name(p.name+'.pre-dps')
            if not backup.exists(): shutil.copy2(p,backup)
            p.write_text(s.rstrip()+"\n\n"+marker+"\nalias dps='$HOME/.local/bin/dps --sudo-proxy'\n")
PY
"$HOME/.local/bin/dps" --help
