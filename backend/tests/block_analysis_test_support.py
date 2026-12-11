from copy import deepcopy
from dataclasses import asdict

from pdf_evidence.semantic_blocks import analyze_blocks
from runtime.infra.local_ai_config import _runtime_lock


class BlockArchive:
    def __init__(self):
        self.responses={};self.raw={};self.requests={}
    def load_block_response(self, identity, signature):
        saved=self.responses.get(identity)
        if saved:assert saved['request_sha256']==signature
        return deepcopy(saved)
    def prepare_block_call(self, identity, number, request):self.requests[(identity,number)]=deepcopy(request)
    def save_block_response(self, identity, number, response):self.raw[(identity,number)]=deepcopy(response)
    def complete_block(self, identity, signature, number, response):
        self.responses[identity]={'request_sha256':signature,'call_number':number,'response':deepcopy(response)}


def run(ctx,state,progress,archive,call,check=lambda:None,snapshots=None):
    snapshots=[] if snapshots is None else snapshots
    def save():snapshots.append({'state':deepcopy(asdict(state)),'progress':deepcopy(progress)})
    return analyze_blocks(ctx,state,progress,lock=_runtime_lock(),
        fits=lambda r:sum(len(s['evidence']) for s in r['sections'])<=1,
        semantic_call=call,archive=archive,checkpoint=save,report=lambda *_:None,check_cancel=check)
