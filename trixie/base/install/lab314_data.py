"""Functional checks for lab314 measurement data and structured logging."""

import io
import json
import logging
from pathlib import Path


def hdf5_roundtrip(root):
    import h5py
    import numpy as np

    data = np.arange(60, dtype=np.int32).reshape(6, 10)
    for label, options in (('default', {}), ('latest', {'libver': 'latest'})):
        file = root/f'{label}.h5'
        with h5py.File(file, 'x', **options) as output:
            dataset = output.create_dataset('measurements', data=data[:2], maxshape=(None, 10),
                                            chunks=(2, 10), compression='gzip', compression_opts=4,
                                            shuffle=True, fletcher32=True)
            dataset.attrs['unit'] = 'count'
            bounds = output.libver
        with h5py.File(file, 'r+') as output:
            dataset = output['measurements']
            dataset.resize(data.shape)
            dataset[2:] = data[2:]
        with h5py.File(file, 'r') as output:
            dataset = output['measurements']
            np.testing.assert_array_equal(dataset[:], data)
            np.testing.assert_array_equal(dataset[1:5:2, 1:9:2], data[1:5:2, 1:9:2])
            assert dataset.maxshape == (None, 10) and dataset.chunks == (2, 10)
            assert dataset.compression == 'gzip' and dataset.compression_opts == 4
            assert dataset.shuffle and dataset.fletcher32 and dataset.attrs['unit'] == 'count'
        print(f'PASS HDF5 {label} bounds {bounds}: append, gzip, shuffle and Fletcher32')


def hdf5_runtime(prefix):
    import h5py
    import netCDF4

    libraries = {Path(line.split(maxsplit=5)[-1]).resolve()
                 for line in Path('/proc/self/maps').read_text().splitlines()
                 if '/libhdf5.so' in line}
    print('HDF5 build/runtime (h5py), runtime (netCDF4):',
          '.'.join(map(str, h5py.version.hdf5_built_version_tuple)),
          h5py.version.hdf5_version, netCDF4.__hdf5libversion__, flush=True)
    if (len(libraries) != 1 or any(not lib.is_relative_to(prefix) for lib in libraries)
            or h5py.version.hdf5_version != netCDF4.__hdf5libversion__):
        raise ValueError(f'Expected one lab314 HDF5 runtime shared by h5py and netCDF4: {sorted(libraries)}')
    print('HDF5 shared library:', next(iter(libraries)), flush=True)


def check_structlog():
    import structlog

    target = io.StringIO()
    logger = logging.Logger('lab314-acceptance')
    logger.addHandler(logging.StreamHandler(target))
    log = structlog.wrap_logger(logger, wrapper_class=structlog.stdlib.BoundLogger,
                                processors=[structlog.stdlib.add_log_level, structlog.processors.JSONRenderer()])
    log.bind(run_id=6).info('measurement', value=42)
    assert json.loads(target.getvalue()) == {'run_id': 6, 'value': 42, 'event': 'measurement', 'level': 'info'}
    print('PASS structlog bound context and JSON output')


def check_serial():
    import serial

    payload = b'lab314\n'
    with serial.serial_for_url('loop://', timeout=1) as port:
        assert port.write(payload) == len(payload) and port.read(len(payload)) == payload
    print('PASS PySerial software loopback')
