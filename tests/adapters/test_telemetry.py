from base64 import b64encode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from agent.adapters.telemetry import Telemetry, turn_context


class ExportTests(unittest.TestCase):
    def test_actual_otlp_upload_is_metadata_only(self):
        packets=[]
        class Receiver(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_POST(self):
                body=self.rfile.read(int(self.headers["Content-Length"]))
                packets.append((self.path,self.headers["Authorization"],body))
                self.send_response(200)
                self.end_headers()
        with ThreadingHTTPServer(("127.0.0.1",0),Receiver) as collector:
            thread=threading.Thread(target=collector.serve_forever,daemon=True)
            thread.start()
            try:
                t=Telemetry("http://127.0.0.1:"+str(collector.server_port),"public","secret")
                with t.tracer.start_as_current_span("chat"), turn_context("session","req"):
                    with t.attempt("demo","assistant") as stats:
                        stats.update(status=200,usage={"prompt_tokens":7,"completion_tokens":3})
                t.close()
            finally:
                collector.shutdown()
                thread.join()
        self.assertEqual(len(packets),1)
        path,auth,body=packets[0]
        self.assertEqual(path,"/api/public/otel/v1/traces")
        self.assertEqual(auth,"Basic "+b64encode(b"public:secret").decode())
        packet=ExportTraceServiceRequest.FromString(body)
        spans=packet.resource_spans[0].scope_spans[0].spans
        gen=next(s for s in spans if s.name=="model.assistant")
        attrs={a.key:a.value for a in gen.attributes}
        self.assertEqual(attrs["gen_ai.usage.input_tokens"].int_value,7)
        self.assertFalse(any(k.endswith((".input",".output")) for k in attrs))
