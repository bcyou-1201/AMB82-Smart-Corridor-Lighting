"""Run the real simulator loop with a virtual clock, without network or serial."""
import json, sys, threading
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"server"))
from app import Application

events = [(1,5,1,True,5),(2,25,1,True,5),(5,65,1,True,5),
          (6,25,1,True,3),(7,5,1,True,3),(10,65,1,True,3),
          (11,65,1,True,0),(12,5,1,True,0),(16,5,1,True,5),
          (17,5,1,False,0),(18,25,1,True,3),(24,5,0,True,5),
          (28,5,0,True,0),(29,45,1,True,1)]
class Driver:
    def __init__(self):
        self.now = 0
        self.events = iter(events)
        self.n = 0
    def wait(self,interval):
        item = next(self.events,None)
        if item is None: return True
        self.now,lux,pir,valid,self.expected = item
        app.controls = dict(lux=lux,pir=pir,sensor_ok=valid)
        return False
    def publish(self,topic,data,retain):
        row=json.loads(data)
        assert row['led_count']==self.expected, row
        self.n+=1
driver=Driver()
app=SimpleNamespace(lock=threading.Lock(),last_advice=None,client=driver,
                    broker_online=False,telemetry_topic='offline')
with patch('app.time.monotonic',lambda: driver.now):
    Application.simulate(app,driver)
assert driver.n==len(events)
print('PASS',driver.n)
