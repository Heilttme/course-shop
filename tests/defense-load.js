import http from 'k6/http';
import { check } from 'k6';
import { Counter } from 'k6/metrics';

const replicas = new Counter('replica_responses');
const target = 'http://haproxy:8081/shop/api/products';

export const options = {
  scenarios: {
    catalog: { executor: 'constant-arrival-rate', rate: 20, timeUnit: '1s', duration: '20s', preAllocatedVUs: 5, maxVUs: 12 },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500'],
    checks: ['rate>0.99'],
    dropped_iterations: ['count==0'],
    'replica_responses{replica:api}': ['count>0'],
    'replica_responses{replica:api2}': ['count>0'],
  },
};

export default function () {
  const response = http.get(target);
  const replica = response.headers['X-Shop-Instance'];
  replicas.add(1, { replica: replica || 'unknown' });
  check(response, {
    'catalog contains products': result => result.status === 200 && result.json().length > 0,
    'response served by a known replica': () => replica === 'api' || replica === 'api2',
  });
}
