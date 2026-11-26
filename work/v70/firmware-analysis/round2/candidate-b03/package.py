"""Package and round-trip verify the Jeep diagnostic build."""
from pathlib import Path
import hashlib
import json
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from decode_packages import transform, MARKER

plain=(HERE/'V70-Jeep-B03.decoded.rom').read_bytes()
validation=json.loads((HERE/'validation.json').read_text())
assert validation['passed']
assert validation['decoded_sha256']==hashlib.sha256(plain).hexdigest()
encrypted=transform(plain,decrypt=False)
package=encrypted+MARKER+hashlib.md5(encrypted).hexdigest().encode('ascii')
assert transform(package[:-48])==plain
assert package[-48:-32]==MARKER
assert package[-32:]==hashlib.md5(package[:-48]).hexdigest().encode('ascii')
assert len(package)==106544
(HERE/'V70-Jeep-B03.rom').write_bytes(package)
report={'build':'B03 Jeep diagnostic','hardware':'KW206RSAT subtype 4.5',
        'package_bytes':len(package),'sha256':hashlib.sha256(package).hexdigest(),
        'decoded_sha256':hashlib.sha256(plain).hexdigest(),'roundtrip_verified':True,
        'checksum_verified':True,'hardware_tested':False,'installed':False,
        'resources':'Stock FLASH 1.0.4','tests':len(validation['cases'])}
(HERE/'package-validation.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
