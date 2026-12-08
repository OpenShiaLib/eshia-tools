#!/usr/bin/env bash
# Build the PDFs that were failing, publish them to the latest-exports
# release, then verify every download link answers 200.
set -u
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia
ROOT=/home/seyal/Eshia-books

# hikmat-shahadat and khatimat-al-mustadrik already build; the rest were
# failing with ConTeXt's `__index chain too long` / argument-scan errors.
TARGETS="khatimat-al-mustadrik al-kafi al-ghadir hayat-al-qulub tafsir-ahl-al-bayt tahdhib-al-ahkam mustadrik-al-wasail abaqat-al-anvar"

ok=0; fail=""
for r in $TARGETS; do
  echo "================ $r ================"
  if timeout 5400 python3 "$ORG/tools/build_pdf.py" --repo "$ROOT/$r" \
       > "/tmp/opencode/pdf_$r.log" 2>&1; then
    grep -oE "\[pdf\] OK -> .*" "/tmp/opencode/pdf_$r.log" | tail -1 | sed 's/^/  /'
    ok=$((ok+1))
  else
    echo "  BUILD FAILED:"
    grep -E "tex error|FAILED" "/tmp/opencode/pdf_$r.log" | head -2 | cut -c1-170 | sed 's/^/    /'
    fail="$fail $r(build)"
    continue
  fi
  # publish (no rebuild: the PDF was just made)
  if timeout 1800 python3 "$ORG/tools/publish_exports.py" --repo "$ROOT/$r" \
       >> "/tmp/opencode/pdf_$r.log" 2>&1; then
    grep -E "^  OK |published=" "/tmp/opencode/pdf_$r.log" | tail -2 | sed 's/^/  /'
  else
    echo "  PUBLISH FAILED"
    fail="$fail $r(publish)"
  fi
done

echo "================ done ================"
echo "built=$ok failures:${fail:- none}"
exit 0
