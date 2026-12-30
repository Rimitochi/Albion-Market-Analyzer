"""Regression fixtures for passive city/chest/purchase reception."""
import struct
import time
import tempfile
from pathlib import Path
from types import SimpleNamespace, ModuleType
from unittest import TestCase
from unittest.mock import patch, Mock
import sys
import main as m


def packet(kind,code,fields,serial):
    def val(x):
        if type(x) is int:return bytes([4])+struct.pack('<h',x)
        if isinstance(x,str):
            data=x.encode();return bytes([7,len(data)])+data
        if isinstance(x,bytes):return bytes([67,len(x)])+x
        if isinstance(x,list):return bytes([68,len(x)])+b''.join(struct.pack('<h',v) for v in x)
        raise TypeError(x)
    fields=dict(fields)
    fields[252 if kind=='event' else 253]=code
    msg=bytes([243,{'request':2,'response':3,'event':4}[kind],code%256])
    if kind=='response':msg+=b'\x00\x00\x08'
    msg+=bytes([len(fields)])+b''.join(bytes([k])+val(v) for k,v in fields.items())
    command=struct.pack('>BBBBII',6,0,0,0,len(msg)+12,serial)+msg
    return b'\x00\x01\x00\x01'+b'\x00'*4+b'abcd'+command


class CaptureTests(TestCase):
    def test_city_chest_purchase_full_packet_path(self):
        capture=m.IntegratedCapture()
        client=('192.0.2.1','192.0.2.2',55555,5056);server=(client[1],client[0],client[3],client[2])
        n=0
        def send(kind,code,fields):
            nonlocal n
            n+=1;incoming=kind!='request'
            capture.process_datagram(incoming,server if incoming else client,packet(kind,code,fields,n))
        # Before any explicit region, chest/purchase must never be guessed.
        send('event',99,{})
        send('request',83,{0:123,1:2,2:0})
        self.assertIn('cidade não identificada',capture.action_report())
        send('response',41,{0:'3004'})
        self.assertEqual(capture.context,('west','Martlock'))
        capture.request_tracking('operation',{'T4_BAG':1},'west',(time.time(),'{}'))
        # Confirmed purchase can be recorded while price-writing queue is full.
        capture.offer_writes=__import__('queue').Queue(maxsize=1)
        capture.enqueue_offers(capture.context,[{}],time.time())
        capture.enqueue_offers(capture.context,[{}],time.time())
        self.assertEqual(capture.offer_dropped,1)
        now=time.time();row=('123','T4_BAG','Martlock',1,'offer',12.5,100,now+3600,now,'local')
        capture.actions.orders[(client,'123')]=(row,125000,now)
        with tempfile.TemporaryDirectory() as d,patch.object(m,'CACHE_DB',Path(d)/'db'),patch.object(m,'ama_index',return_value={101:'T4_BAG'}):
            send('request',83,{0:123,1:2,2:0})
            send('response',83,{})
            with m.db_session() as db:
                rows=m.hist.rows(db,'west','Compra')
                self.assertEqual((len(rows),rows[0]['qty'],rows[0]['raw']),(1,2,125000))
            guid=b'A'*16;other=b'B'*16
            send('request',98,{0:44,2:guid})
            send('event',30,{0:77,1:101,2:3,6:1})
            send('event',99,{0:44,1:guid,2:other,3:[77]})
            data=m.ama_last_chest('west')
            self.assertEqual(data[0],'Martlock')
            self.assertEqual(data[3],[['T4_BAG',101,1,3]])
        send('response',41,{0:'5000'})
        self.assertEqual(capture.context,('west','Brecilien'))
        send('response',41,{0:'9999'})
        self.assertIsNone(capture.context)

    def test_interfaces_persistent_and_one_failure_does_not_stop_others(self):
        capture=m.IntegratedCapture()
        good=Mock()
        conf=SimpleNamespace(use_pcap=True,L2listen=Mock(side_effect=[OSError('adapter indisponível'),good]))
        calls=[]
        def sniff(**kwargs):
            self.assertEqual(kwargs['opened_socket'],[good])
            calls.append(kwargs)
            if len(calls)==4:capture.stop()
        scapy=ModuleType('scapy');api=ModuleType('scapy.all')
        api.conf=conf;api.sniff=sniff;api.get_working_ifaces=lambda:['bad','good','Loopback']
        api.UDP=object();api.IP=object();api.IPv6=object()
        with patch.dict(sys.modules,{'scapy':scapy,'scapy.all':api}):
            capture.run()
        self.assertEqual(len(calls),4)
        self.assertEqual(conf.L2listen.call_count,2)
        good.close.assert_called_once()
        self.assertIn('Interface não aberta',capture.action_report())

    def test_async_price_writer_commits_original_city(self):
        capture=m.IntegratedCapture()
        seen=time.time();capture.enqueue_offers(('west','Martlock'),[{}],seen)
        capture.stop() # writer still drains received batch
        with patch.object(m,'store_local_orders',return_value=1) as persist:
            capture.write_offers()
        self.assertEqual(capture.count,1)
        self.assertEqual(persist.call_args.args[:3],('west',[{}],'Martlock'))
        self.assertEqual(persist.call_args.kwargs['now'],seen)
