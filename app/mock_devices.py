"""
Mock Network Simulator
Simulates network devices for testing without real hardware

Topology data lives in config/mock_topology.yaml.
All MAC addresses use the RFC 9542 documentation range: 00:00:5E:00:53:00-FF
"""

import logging
import os
import yaml

logger = logging.getLogger(__name__)

# Load mock topology from YAML once at import time
_YAML_PATH = os.path.join(os.path.dirname(__file__), '..', 'config', 'mock_topology.yaml')
if not os.path.exists(_YAML_PATH):
    _YAML_PATH = os.path.join(os.path.dirname(__file__), 'config', 'mock_topology.yaml')

with open(_YAML_PATH, 'r') as _f:
    _MOCK_DEVICES = yaml.safe_load(_f)


class MockNetworkDevice:
    """Simulates a network device with CDP/LLDP capabilities"""

    MOCK_DEVICES = _MOCK_DEVICES

    def __init__(self, host: str, device_type: str, username: str, password: str):
        """Initialize mock device"""
        self.host = host
        self.device_type = device_type
        self.username = username
        self.password = password

        if host not in self.MOCK_DEVICES:
            raise Exception(
                f"Mock device {host} not found. "
                f"Available: {', '.join(self.MOCK_DEVICES.keys())}"
            )

        self.device_config = self.MOCK_DEVICES[host]
        logger.info(f"[MOCK] Connected to {self.device_config['hostname']} ({host})")

    def find_prompt(self) -> str:
        """Return device prompt"""
        return f"{self.device_config['hostname']}#"

    def send_command(self, command: str, **kwargs) -> str:
        """Simulate command execution"""
        logger.info(f"[MOCK] Executing: {command} on {self.device_config['hostname']}")

        if "show version" in command or "show system info" in command:
            return self.device_config.get("version_output", "")
        elif "show cdp neighbors detail" in command:
            return self.device_config.get("cdp_output", "")
        elif "show lldp neighbors detail" in command:
            return self.device_config.get("lldp_output", "")
        elif "ospf neighbor" in command or "ospf neighbors" in command or "ospf adjacency" in command:
            return self.device_config.get("ospf_output", "")
        elif "eigrp neighbor" in command or "eigrp neighbors" in command:
            return self.device_config.get("eigrp_output", "")
        elif "bgp neighbor" in command or "bgp neighbors" in command or "bgp ipv4 unicast neighbor" in command:
            return self.device_config.get("bgp_output", "")
        elif "isis neighbor" in command or "isis adjacency" in command:
            return self.device_config.get("isis_output", "")
        elif "show ip arp" in command or "show arp" in command or "show iparp" in command:
            return self.device_config.get("arp_output", "")
        else:
            return ""

    def disconnect(self):
        """Simulate disconnect"""
        logger.info(f"[MOCK] Disconnected from {self.device_config['hostname']}")


def is_mock_mode(host: str) -> bool:
    """Check if this IP should use mock mode"""
    return host in MockNetworkDevice.MOCK_DEVICES


def get_mock_connection(host: str, device_type: str, username: str, password: str):
    """Return a mock device connection"""
    return MockNetworkDevice(host, device_type, username, password)
