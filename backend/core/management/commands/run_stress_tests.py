import json
import logging
import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import local

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from core.models import Agent, Customer, Device, Tenant, UserProfile, WorkOrder


_thread_local = local()


def _percentile(data, p):
    if not data:
        return 0
    data = sorted(data)
    k = int(len(data) * p)
    k = min(max(k, 0), len(data) - 1)
    return data[k]


def _make_client():
    cached = getattr(_thread_local, "client", None)
    if cached is not None:
        return cached
    client = APIClient()
    client.raise_request_exception = False
    user, _ = User.objects.get_or_create(username='stress_admin')
    tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
    profile, _ = UserProfile.objects.get_or_create(user=user, defaults={'role': 'xinnai', 'tenant': tenant})
    changed = False
    if profile.role != 'xinnai':
        profile.role = 'xinnai'
        changed = True
    if profile.tenant_id != tenant.id:
        profile.tenant = tenant
        changed = True
    if changed:
        profile.save(update_fields=['role', 'tenant'])
    token, _ = Token.objects.get_or_create(user=user)
    client.defaults['HTTP_AUTHORIZATION'] = f'Token {token.key}'
    client.defaults['HTTP_X_ACTOR'] = 'stress'
    _thread_local.client = client
    return client


def _seed_base():
    tenant, _ = Tenant.objects.get_or_create(slug='default', defaults={'name': 'Default Tenant'})
    agent, _ = Agent.objects.get_or_create(name='压力代理商', defaults={'status': 'active', 'country': 'China', 'tenant': tenant})
    customer, _ = Customer.objects.get_or_create(
        name='压力客户',
        defaults={'customer_type': 'terminal', 'contact_name': '压力用户', 'contact_phone': '13800001234', 'tenant': tenant},
    )
    device, _ = Device.objects.get_or_create(
        sn='SN-STRESS-001',
        defaults={'name': '呼吸机', 'model': 'ST30', 'tenant': tenant},
    )
    return agent, customer, device


def _stress_create_work_order(agent_id, device_id):
    client = _make_client()
    start = time.perf_counter()
    try:
        res = client.post(
        '/api/work-orders/',
        {
            'source': 'terminal',
            'agent': agent_id,
            'device': device_id,
            'contact_name': '压力测试',
            'contact_phone': '13800001235',
            'device_sn': 'SN-STRESS-001',
            'description': '压测工单',
        },
        format='json',
    )
        cost = (time.perf_counter() - start) * 1000
        return res.status_code, cost
    except Exception:
        cost = (time.perf_counter() - start) * 1000
        return 500, cost


def _stress_update_work_order(work_order_id):
    client = _make_client()
    start = time.perf_counter()
    try:
        res = client.patch(
        f'/api/work-orders/{work_order_id}/',
        {'description': '压测更新'},
        format='json',
    )
        cost = (time.perf_counter() - start) * 1000
        return res.status_code, cost
    except Exception:
        cost = (time.perf_counter() - start) * 1000
        return 500, cost


def _fuzz_cases():
    return [
        ('/api/work-orders/', {'source': 'terminal'}),
        ('/api/work-orders/', {'source': 'bad', 'contact_name': 'x'}),
        ('/api/part-requests/', {'part_name': ''}),
        ('/api/warranty-decisions/', {'result': 'in'}),
        ('/api/repair-reports/', {'repair_type': 'bad'}),
        ('/api/complaints/', {'level': 'unknown'}),
    ]


class Command(BaseCommand):
    help = 'Run stress + fuzz tests (in-process APIClient).'

    def add_arguments(self, parser):
        parser.add_argument('--concurrency', type=int, default=10)
        parser.add_argument('--requests', type=int, default=1000)
        parser.add_argument('--fuzz', type=int, default=200)
        parser.add_argument('--json-out', default='', help='write json report to a file')

    def handle(self, *args, **options):
        logging.getLogger("django.request").setLevel(logging.ERROR)
        concurrency = options['concurrency']
        total = options['requests']
        fuzz_n = options['fuzz']

        agent, customer, device = _seed_base()

        # Stress: create work orders
        create_lat = []
        create_ok = 0
        create_err = 0
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            futures = [ex.submit(_stress_create_work_order, agent.id, device.id) for _ in range(total)]
            for fut in as_completed(futures):
                code, cost = fut.result()
                create_lat.append(cost)
                if code == 201:
                    create_ok += 1
                else:
                    create_err += 1

        # Stress: update some work orders
        ids = list(WorkOrder.objects.order_by('-id').values_list('id', flat=True)[:min(500, total)])
        update_lat = []
        update_ok = 0
        update_err = 0
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            futures = [ex.submit(_stress_update_work_order, wid) for wid in ids]
            for fut in as_completed(futures):
                code, cost = fut.result()
                update_lat.append(cost)
                if code == 200:
                    update_ok += 1
                else:
                    update_err += 1

        # Fuzz
        fuzz_fail = 0
        client = _make_client()
        cases = _fuzz_cases()
        for _ in range(fuzz_n):
            path, payload = random.choice(cases)
            res = client.post(path, payload, format='json')
            if res.status_code >= 400:
                fuzz_fail += 1

        report = {
            'timestamp': timezone.now().isoformat(),
            'stress_create': {
                'total': total,
                'ok': create_ok,
                'errors': create_err,
                'p50_ms': round(_percentile(create_lat, 0.5), 2),
                'p95_ms': round(_percentile(create_lat, 0.95), 2),
                'p99_ms': round(_percentile(create_lat, 0.99), 2),
                'avg_ms': round(statistics.mean(create_lat), 2),
            },
            'stress_update': {
                'total': len(ids),
                'ok': update_ok,
                'errors': update_err,
                'p50_ms': round(_percentile(update_lat, 0.5), 2),
                'p95_ms': round(_percentile(update_lat, 0.95), 2),
                'p99_ms': round(_percentile(update_lat, 0.99), 2),
                'avg_ms': round(statistics.mean(update_lat), 2) if update_lat else 0,
            },
            'fuzz': {
                'total': fuzz_n,
                'failures': fuzz_fail,
            },
        }

        json_out = (options.get('json_out') or '').strip()
        if json_out:
            with open(json_out, 'w', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
        self.stdout.write(self.style.SUCCESS(json.dumps(report, ensure_ascii=False, indent=2)))
