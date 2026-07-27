#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

export CUDA_VISIBLE_DEVICES=""

echo "╔══════════════════════════════════════════╗"
echo "║  Pipeline Integration Test              ║"
echo "╚══════════════════════════════════════════╝"
echo ""

# 1. Health check - all services
echo "── 1. Checking services are up ──"
for svc in "OCR:8001" "Classifier:8004" "RAG:8003" "Integrated:8002"; do
    name="${svc%%:*}"
    port="${svc##*:}"
    if curl -s --max-time 2 "http://localhost:$port/" > /dev/null 2>&1; then
        echo "  ✓ $name (port $port)"
    else
        echo "  ✗ $name (port $port) - NOT RUNNING"
    fi
done
echo ""

# 2. Create a test Arabic text file for OCR (simulating document text)
echo "── 2. Creating test evidence text ──"
cat > /tmp/test_evidence.txt << 'TEXT'
تحقيق في قضية احتيال مالي
تم تحرير المحضر رقم 1234 لسنة 2024 بخصوص قيام المتهم أحمد محمد عبدالله
بالاحتيال على المجني عليه عن طريق إنشاء صفحة مزيفة على فيسبوك
وقد قام بتحويل مبلغ خمسين ألف جنيه مصري عبر حسابه البنكي
رقم 1234567890123456 في بنك مصر
وذلك في تاريخ 15 يناير 2024
TEXT
echo "  ✓ Test file created"
echo ""

# 3. Test OCR with text file
echo "── 3. Testing OCR text extraction ──"
OCR_RESULT=$(curl -s --max-time 60 -X POST http://localhost:8001/ocr/extract \
    -F "file=@/tmp/test_evidence.txt" 2>&1)
if echo "$OCR_RESULT" | python3 -c "import sys,json; d=json.load(sys.stdin); print('  crime_type:', d.get('crime_type','?')); print('  language:', d.get('document_language','?')); print('  confidence:', d.get('confidence','?'))" 2>/dev/null; then
    echo "  ✓ OCR extraction successful"
else
    echo "  ✗ OCR failed: $(echo "$OCR_RESULT" | head -c 200)"
fi
echo ""

# 4. Test Classifier
echo "── 4. Testing Crime Classification ──"
CLASS_RESULT=$(curl -s --max-time 15 -X POST http://localhost:8004/classifier/classify \
    -H "Content-Type: application/json" \
    -d "{\"text\":\"$(cat /tmp/test_evidence.txt | head -c 500)\", \"entities\":{}}" 2>&1)
if echo "$CLASS_RESULT" | python3 -c "import sys,json; d=json.load(sys.stdin); print('  crime_type:', d.get('crime_type','?')); print('  confidence:', d.get('confidence','?'))" 2>/dev/null; then
    echo "  ✓ Classification attempted"
else
    echo "  ✗ Classification failed: $(echo "$CLASS_RESULT" | head -c 200)"
fi
echo ""

# 5. Test Integrated Pipeline
echo "── 5. Testing Integrated OCR+RAG Pipeline ──"
INT_RESULT=$(curl -s --max-time 120 -X POST http://localhost:8002/analyze \
    -F "file=@/tmp/test_evidence.txt" -F "top_k=3" 2>&1)
if echo "$INT_RESULT" | python3 -c "import sys,json; d=json.load(sys.stdin); print('  crime_type:', d.get('ocr_results',{}).get('crime_type','?')); print('  summary:', d.get('ocr_results',{}).get('summary','?')[:80]); print('  total_latency_ms:', d.get('total_latency_ms','?'))" 2>/dev/null; then
    echo "  ✓ Integrated pipeline completed"
else
    echo "  ✗ Integrated pipeline failed: $(echo "$INT_RESULT" | head -c 200)"
fi
echo ""

echo "── Tests Complete ──"
