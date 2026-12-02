f="$1"; o="ex/$(echo "$f" | md5sum | cut -c1-12)_$(basename "$f" | cut -d_ -f1).csv"
[ -f "$o" ] && exit 0
python3 ext90.py "$f" "$o.tmp" && mv "$o.tmp" "$o"
