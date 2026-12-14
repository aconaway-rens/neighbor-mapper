"""
Neighbor Mapper Flask Application
Web interface for network topology discovery
"""

import io
import json
import logging
import os
from flask import Flask, render_template, request, jsonify, send_file
from device_detector import DeviceTypeDetector
from discovery import TopologyDiscoverer, Topology, Link, render_topology_tree, DiscoveryError
from visualizer import NetworkVisualizer
import exporter

# Read version
VERSION = "0.2"
try:
    with open('/app/VERSION', 'r') as f:
        VERSION = f.read().strip()
except:
    pass

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler('/app/logs/app.log'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

app = Flask(__name__)

# Initialize device type detector
detector = DeviceTypeDetector()

# Common device types for dropdown
DEVICE_TYPES = [
    ('cisco_ios', 'Cisco IOS'),
    ('cisco_xe', 'Cisco IOS-XE'),
    ('cisco_nxos', 'Cisco NX-OS'),
    ('cisco_xr', 'Cisco IOS-XR'),
    ('arista_eos', 'Arista EOS'),
    ('juniper_junos', 'Juniper JunOS'),
    ('paloalto_panos', 'Palo Alto PAN-OS'),
    ('mikrotik_routeros', 'MikroTik RouterOS'),
    ('fortinet', 'Fortinet FortiGate'),
    ('hp_procurve', 'HP ProCurve'),
    ('hp_comware', 'HPE Comware'),
    ('aruba_os', 'Aruba OS-CX'),
    ('dell_os10', 'Dell OS10'),
    ('dell_force10', 'Dell Force10'),
    ('extreme', 'Extreme ExtremeXOS'),
    ('extreme_vsp', 'Extreme VOSS'),
    ('ubiquiti_edge', 'Ubiquiti EdgeOS'),
    ('barracuda', 'Barracuda'),
]


@app.route('/')
def index():
    """Main page with discovery form"""
    return render_template('index.html', device_types=DEVICE_TYPES, version=VERSION)


@app.route('/discover', methods=['POST'])
def discover():
    """Handle discovery request"""
    # Get form data
    seed_ip = request.form.get('seed_ip', '').strip()
    device_type = request.form.get('device_type', '').strip()
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    max_depth = int(request.form.get('max_depth', 3))
    
    # Display filters default to all-on (client-side only, not in the discovery form)
    filters = {
        'include_routers': True, 'include_switches': True,
        'include_phones': True, 'include_servers': True,
        'include_aps': True, 'include_other': True,
        'include_l3': True, 'include_arp': True,
    }

    # Validate inputs
    if not all([seed_ip, device_type, username, password]):
        return render_template('index.html', 
                             device_types=DEVICE_TYPES,
                             version=VERSION,
                             error="All fields are required")
    
    logger.info(f"Discovery request: seed={seed_ip}, type={device_type}, user={username}, depth={max_depth}")
    logger.info(f"Filters: {filters}")
    
    try:
        # Create discoverer (always discovers everything; filters are display-only)
        discoverer = TopologyDiscoverer(detector, max_depth=max_depth)
        
        # Run discovery
        topology = discoverer.discover(seed_ip, device_type, username, password)
        
        # Render topology as text tree
        tree_output = render_topology_tree(topology)
        
        # Prepare summary
        total_devices = len(topology.devices)
        
        # Count unique links (each edge only once, not both directions)
        unique_links = set()
        for device in topology.devices.values():
            for link in device.links:
                # Create a sorted tuple so (A,B) and (B,A) are the same
                link_pair = tuple(sorted([link.local_device, link.remote_device]))
                unique_links.add(link_pair)
        total_links = len(unique_links)
        
        summary = {
            'devices': total_devices,
            'links': total_links,
            'visited': list(discoverer.visited),
            'failed': discoverer.failed,
            'failed_count': len(discoverer.failed)
        }
        
        logger.info(f"Discovery complete: {total_devices} devices, {total_links} links")

        # Store topology data for export
        export_key = seed_ip.replace('.', '_')
        try:
            topo_data = exporter.topology_to_dict(
                topology,
                seed_ip=seed_ip,
                params={'max_depth': max_depth, 'filters': filters, 'failed_count': len(discoverer.failed)},
            )
            topo_path = os.path.join('/tmp', f"topology_{export_key}.json")
            with open(topo_path, 'w') as f:
                f.write(exporter.generate_json(topo_data))
            logger.info(f"Saved topology data for export: {topo_path}")
        except Exception as e:
            logger.warning(f"Failed to save topology export data: {e}")
            export_key = None

        # Generate network visualization
        viz_file = None
        try:
            # Convert topology to dict format for visualizer
            topology_dict = {}
            for device_name, device in topology.devices.items():
                neighbors = []
                for link in device.links:
                    neighbors.append({
                        'neighbor_device': link.remote_device,
                        'local_interface': link.local_intf,
                        'remote_interface': link.remote_intf,
                        'protocols': link.protocols or [],
                    })
                
                # Use device_category for visualization, fallback to 'unknown'
                device_category = device.device_category if device.device_category else 'unknown'

                topology_dict[device_name] = {
                    'device_type': device_category,  # Visualizer expects category here
                    'has_routing': device.has_routing,  # For L3 switch labeling
                    'neighbors': neighbors,
                    'arp_entries': device.arp_entries,
                    'arp_count': len(device.arp_entries),
                }
            
            # Generate visualization with seed device
            # Find the hostname that corresponds to the seed IP
            seed_hostname = None
            for device_name, device in topology.devices.items():
                if device.mgmt_ip == seed_ip:
                    seed_hostname = device_name
                    break
            
            visualizer = NetworkVisualizer(topology_dict, seed_device=seed_hostname,
                                          initial_filters=filters)
            viz_filename = f"topology_{seed_ip.replace('.', '_')}.html"
            viz_path = os.path.join('/tmp', viz_filename)
            visualizer.generate_html(viz_path)
            viz_file = viz_filename
            logger.info(f"Generated visualization: {viz_path} (seed: {seed_hostname})")
        except Exception as e:
            logger.warning(f"Failed to generate visualization: {e}")
        
        # Build topology JSON for client-side tree rendering and filtering
        topology_json_data = {
            'devices': [],
            'links': [],
            'seed_hostname': seed_hostname,
        }
        for dname, dobj in topology.devices.items():
            topology_json_data['devices'].append({
                'hostname': dname,
                'mgmt_ip': dobj.mgmt_ip,
                'device_category': dobj.device_category or 'unknown',
            })
            for lnk in dobj.links:
                topology_json_data['links'].append({
                    'local_device': lnk.local_device,
                    'local_intf': lnk.local_intf,
                    'remote_device': lnk.remote_device,
                    'remote_intf': lnk.remote_intf,
                    'remote_ip': lnk.remote_ip,
                    'protocols': lnk.protocols or [],
                    'link_type': 'l3' if (set(p.upper() for p in (lnk.protocols or [])) <= {'OSPF','EIGRP','BGP','IS-IS'} and lnk.protocols) else 'l2',
                })

        return render_template('index.html',
                             device_types=DEVICE_TYPES,
                             version=VERSION,
                             topology=tree_output,
                             topology_json=json.dumps(topology_json_data),
                             filters_json=json.dumps(filters),
                             summary=summary,
                             visualization=viz_file,
                             export_key=export_key,
                             success=True)
    
    except DiscoveryError as e:
        logger.error(f"Discovery error: {e.message}")
        return render_template('index.html',
                             device_types=DEVICE_TYPES,
                             version=VERSION,
                             error=f"Discovery failed: {e.message}")
    
    except Exception as e:
        logger.exception("Unexpected error during discovery")
        return render_template('index.html',
                             device_types=DEVICE_TYPES,
                             version=VERSION,
                             error=f"Unexpected error: {str(e)}")


@app.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({'status': 'healthy'})


@app.route('/visualization/<filename>')
def serve_visualization(filename):
    """Serve generated visualization files"""
    try:
        file_path = os.path.join('/tmp', filename)
        if os.path.exists(file_path):
            return send_file(file_path, mimetype='text/html')
        else:
            return "Visualization file not found", 404
    except Exception as e:
        logger.error(f"Error serving visualization: {e}")
        return "Error loading visualization", 500


def _load_export_data(key):
    """Load stored topology JSON for a given export key, or return None."""
    topo_path = os.path.join('/tmp', f"topology_{key}.json")
    if not os.path.exists(topo_path):
        return None
    with open(topo_path, 'r') as f:
        return json.load(f)


@app.route('/export/json/<key>')
def export_json(key):
    """Download topology as JSON"""
    data = _load_export_data(key)
    if data is None:
        return "Export data not found. Run a discovery first.", 404
    json_bytes = exporter.generate_json(data).encode('utf-8')
    return send_file(
        io.BytesIO(json_bytes),
        mimetype='application/json',
        as_attachment=True,
        download_name=f"topology_{key}.json",
    )


@app.route('/export/csv/<key>')
def export_csv(key):
    """Download topology as CSV"""
    data = _load_export_data(key)
    if data is None:
        return "Export data not found. Run a discovery first.", 404
    csv_bytes = exporter.generate_csv(data).encode('utf-8')
    return send_file(
        io.BytesIO(csv_bytes),
        mimetype='text/csv',
        as_attachment=True,
        download_name=f"topology_{key}.csv",
    )


@app.route('/export/pdf/<key>')
def export_pdf(key):
    """Download topology as PDF"""
    data = _load_export_data(key)
    if data is None:
        return "Export data not found. Run a discovery first.", 404
    pdf_bytes = exporter.generate_pdf(data)
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype='application/pdf',
        as_attachment=True,
        download_name=f"topology_{key}.pdf",
    )


@app.route('/export/topology/<key>')
def export_topology(key):
    """Download complete topology save file"""
    data = _load_export_data(key)
    if data is None:
        return "Export data not found. Run a discovery first.", 404
    save_bytes = exporter.generate_topology_save(data).encode('utf-8')
    return send_file(
        io.BytesIO(save_bytes),
        mimetype='application/json',
        as_attachment=True,
        download_name=f"topology_{key}_save.json",
    )


@app.route('/load', methods=['POST'])
def load_topology():
    """Load a previously saved topology file"""
    uploaded = request.files.get('topology_file')
    if not uploaded:
        return render_template('index.html', device_types=DEVICE_TYPES,
                               version=VERSION,
                               error="No file selected")
    try:
        content = uploaded.read().decode('utf-8')
        data = exporter.load_topology_save(content)
    except (ValueError, json.JSONDecodeError) as e:
        return render_template('index.html', device_types=DEVICE_TYPES,
                               version=VERSION,
                               error=f"Invalid topology file: {e}")

    # Store for export buttons to work
    seed_ip = data.get('seed_ip', 'loaded')
    export_key = f"loaded_{seed_ip.replace('.', '_')}"
    topo_path = os.path.join('/tmp', f"topology_{export_key}.json")
    with open(topo_path, 'w') as f:
        f.write(json.dumps(data, indent=2))

    # Build topology_dict for the visualizer from saved data
    topology_dict = {}
    for device in data.get('devices', []):
        hostname = device.get('hostname', 'Unknown')
        topology_dict[hostname] = {
            'device_type': device.get('device_category') or 'unknown',
            'has_routing': device.get('has_routing', False),
            'neighbors': [],
            'arp_entries': device.get('arp_entries', []),
            'arp_count': len(device.get('arp_entries', [])),
        }

    # Build neighbor lists from links
    for link in data.get('links', []):
        src = link.get('local_device')
        if src in topology_dict:
            protocols = link.get('protocols', '')
            proto_list = protocols.split('+') if protocols else []
            topology_dict[src]['neighbors'].append({
                'neighbor_device': link.get('remote_device'),
                'local_interface': link.get('local_interface'),
                'remote_interface': link.get('remote_interface'),
                'protocols': proto_list,
            })

    # All filters on for loaded topologies
    all_filters = {
        'include_routers': True, 'include_switches': True,
        'include_phones': True, 'include_servers': True,
        'include_aps': True, 'include_other': True,
        'include_l3': True, 'include_arp': True,
    }

    # Generate visualization
    viz_file = None
    try:
        # Find seed device hostname
        seed_hostname = None
        for device in data.get('devices', []):
            if device.get('mgmt_ip') == seed_ip:
                seed_hostname = device.get('hostname')
                break

        visualizer = NetworkVisualizer(
            topology_dict, seed_device=seed_hostname,
            initial_filters=all_filters)
        viz_filename = f"topology_{export_key}.html"
        viz_path = os.path.join('/tmp', viz_filename)
        visualizer.generate_html(viz_path)
        viz_file = viz_filename
    except Exception as e:
        logger.warning(f"Failed to generate visualization from load: {e}")

    # Reconstruct Topology object for text tree rendering
    topology_obj = Topology()
    for device in data.get('devices', []):
        topology_obj.add_device(
            hostname=device.get('hostname', 'Unknown'),
            mgmt_ip=device.get('mgmt_ip'),
            device_type=device.get('device_type'),
            device_category=device.get('device_category'),
            platform=device.get('platform'),
        )
    for link in data.get('links', []):
        protocols = link.get('protocols', '')
        proto_list = protocols.split('+') if protocols else []
        topology_obj.add_link(Link(
            local_device=link.get('local_device', ''),
            local_intf=link.get('local_interface', '?'),
            remote_device=link.get('remote_device', ''),
            remote_intf=link.get('remote_interface', '?'),
            remote_ip=link.get('remote_ip'),
            protocols=proto_list,
        ))
    tree_output = render_topology_tree(topology_obj, root=seed_hostname)

    summary_data = data.get('summary', {})
    summary = {
        'devices': summary_data.get('device_count', 0),
        'links': summary_data.get('link_count', 0),
        'visited': [],
        'failed': {},
        'failed_count': data.get('params', {}).get('failed_count', 0),
    }

    # Build topology JSON for client-side tree rendering and filtering
    topology_json_data = {
        'devices': [],
        'links': [],
        'seed_hostname': seed_hostname,
    }
    for device in data.get('devices', []):
        topology_json_data['devices'].append({
            'hostname': device.get('hostname', 'Unknown'),
            'mgmt_ip': device.get('mgmt_ip'),
            'device_category': device.get('device_category') or 'unknown',
        })
    for link in data.get('links', []):
        protocols_str = link.get('protocols', '')
        proto_list = protocols_str.split('+') if protocols_str else []
        proto_set = {p.upper() for p in proto_list}
        l3_protos = {'OSPF', 'EIGRP', 'BGP', 'IS-IS'}
        link_type = 'l3' if (proto_set and proto_set <= l3_protos) else 'l2'
        topology_json_data['links'].append({
            'local_device': link.get('local_device'),
            'local_intf': link.get('local_interface', '?'),
            'remote_device': link.get('remote_device'),
            'remote_intf': link.get('remote_interface', '?'),
            'remote_ip': link.get('remote_ip'),
            'protocols': proto_list,
            'link_type': link_type,
        })

    return render_template('index.html',
                           device_types=DEVICE_TYPES,
                           version=VERSION,
                           topology=tree_output,
                           topology_json=json.dumps(topology_json_data),
                           filters_json=json.dumps(all_filters),
                           summary=summary,
                           visualization=viz_file,
                           export_key=export_key,
                           loaded=True,
                           success=True)


if __name__ == '__main__':
    logger.info("Starting Neighbor Mapper application")
    app.run(host='0.0.0.0', port=8000, debug=False)
