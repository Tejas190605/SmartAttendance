import sys, os, json
sys.path.insert(0, os.path.abspath('.'))
from app import create_app

app = create_app(test_config={"TESTING": True, "ARDUINO_ENABLED": False})
routes = []
for rule in app.url_map.iter_rules():
    endpoint = rule.endpoint
    methods = sorted(list(rule.methods - {'OPTIONS', 'HEAD'}))
    routes.append({
        'rule': str(rule),
        'endpoint': endpoint,
        'methods': methods,
        'blueprint': endpoint.split('.')[0] if '.' in endpoint else 'app'
    })

routes.sort(key=lambda x: x['rule'])
os.makedirs('qa_reports', exist_ok=True)
with open('qa_reports/route_discovery.json', 'w') as f:
    json.dump(routes, f, indent=2)

print(f"Total routes discovered: {len(routes)}")
for r in routes:
    print(f"{', '.join(r['methods']):<12} {r['rule']:<45} -> {r['endpoint']}")
