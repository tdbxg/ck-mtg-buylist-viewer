"""Separate the age/completeness of retained prices from refresh health."""
from datetime import datetime, timezone

def parsed(value):
 try:
  at=datetime.fromisoformat(value.replace('Z','+00:00'))
  return at if at.tzinfo else None
 except (ValueError,TypeError,AttributeError): return None

def source_health(meta, receipt, now=None):
 now=now or datetime.now(timezone.utc); at=parsed(meta.get('collectedAt')); checked=parsed(receipt.get('checkedAt'))
 relevant=bool(checked and (not at or checked>=at)); state=receipt.get('status') if relevant else None
 fresh=bool(at and 0 <= (now-at).total_seconds() < 86400)
 current=state if state in ('blocked','failed') else ('ok' if fresh else 'stale')
 return {'status':'ok' if current=='ok' else 'retained','currentSourceStatus':current,
         'capturedAt':meta.get('collectedAt'),'checkedAt':receipt.get('checkedAt') if relevant else None,
         'httpStatus':receipt.get('httpStatus') if relevant else None,'error':receipt.get('error') if relevant else None,
         'refreshAllowed':current!='blocked','quoteFresh':fresh,
         'coverage':'公开清单快照；保留原始采集时间，刷新受阻或陈旧不代表当前可兑现报价' if current!='ok' else '公开清单全部正价；未核对版本也保留展示'}
