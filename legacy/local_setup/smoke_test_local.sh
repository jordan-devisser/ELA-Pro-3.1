set -e

BACKEND_URL="${BACKEND_URL:-http://127.0.0.1:8008}"

echo "Testing backend health..."
curl --fail "$BACKEND_URL/debug/test"

echo
echo "Testing vector store status..."
curl --fail "$BACKEND_URL/debug/documents"

echo
echo "Testing local question endpoint..."
curl --fail "$BACKEND_URL/questions?task_name=General%20Task%202"

echo
echo "Smoke test complete."