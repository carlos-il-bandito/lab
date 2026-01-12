import re
import os
import time
import csv

from netmiko import ConnectHandler
from concurrent.futures import ThreadPoolExecutor, as_completed

# ===
# Set default values for SSH connection
# ===

defaultSSHParams = {
    'device_type': 'cisco_ios',
    'username': 'admin',
    'password': 'P@$$w0rd'
}


# ===
# IOS image info
# ===

imageRepo = r'C:\Program Files\Tftpd64'
imageName = 'cat9k_lite_iosxe.17.15.04.SPA.bin'
expectedMD5 = 'be38038145abd342a18a2c92e8559d05'
imagePath = os.path.join(imageRepo, imageName)

# ===
# TFTP server info
# ===

tftpServerIP = '10.0.0.170'



def GetDevicesList(csv_file='devices.csv'):
    devices = []
    with open(csv_file, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            devices.append({
                'ip': row['ip'],
                'hostname': row['hostname']
            })
    return devices


# ===
# Get free space on device flash
# ===


def GetFreeSpace(ssh):
    
    output = ssh.send_command('show flash:')

    match = re.search(r'(\d+)\s+bytes available', output)
    if match:
        free_bytes = int(match.group(1))
        free_mb = round(free_bytes / (1024*1024), 2)
        return round(free_mb, 2)
    else:
        return None


# ===
# Get image size
# ===

def GetImageSize(imagePath):

    if not os.path.isfile(imagePath):
        raise FileNotFoundError(f'Image file not exist: {imagePath}')
    
    size_bytes = os.path.getsize(imagePath)
    size_mb = size_bytes / (1024*1024)

    return round(size_mb, 2)

# ===
# Check if can send image to device
# ===

def ImageExistsOnFlash(ssh, imageName, prefix):
    output = ssh.send_command(f'show flash:')

    if imageName in output:
        print(f"{prefix} File {imageName} already exists on device flash")
        return True
    return False

def CanCopyFile(ssh, imagePath, prefix):
    free_space = GetFreeSpace(ssh)
    file_size = GetImageSize(imagePath)

    if free_space is None:
        print(f'{prefix} Cannot get free space on device')
        return False

    print(f'{prefix} Free space on device: {free_space} MB')
    print(f'{prefix} Image size: {file_size} MB')

    if free_space > file_size:
        print(f'{prefix} Free space OK')
        return True
    else:
        print(f'{prefix} Free space FALSE')
        return False

# ===
# Send ios image to the device
# ===

def SendImageTFTP(ssh, imageName, tftpServerIP, prefix, pollInterval=10):
    elapsed = 0
    cmd = f'copy tftp://{tftpServerIP}/{imageName} flash:{imageName}'
    print(f"{prefix} Attempting to connect to TFTP server {tftpServerIP}...")
    

    try:
        output = ssh.send_command_timing(cmd)
        print(output, end="")

        if "Destination filename" in output:
            output += ssh.send_command_timing("\n")
            print("\n", output, end="")     


        while True:
            chunk = ssh.read_channel()

            if chunk:
                elapsed += pollInterval
                print(f"\n{prefix} Copying timer: {elapsed}s...")
                print(f'{prefix} {chunk}', end="")
                #output += chunk
            
                if "error" in chunk.lower() or "timed out" in chunk.lower():
                    print(f"\n{prefix} TFTP error detected - copy aborted")
                    return False
                                
                if "copied" in chunk.lower():
                    print(f"{prefix} Copy completed: {imageName} is now in flash")
                    return True
            else:
                time.sleep(pollInterval)

    except Exception as e:
        print(f'Exception during TFTP copy: {e} \n')

def VerifyImageMD5(ssh, imageName, expectedMD5, prefix):
    try:
        print(f"{prefix} Starting MD5 verification for {imageName}...")

        cmd = f'verify /md5 flash:{imageName}'
        output = ssh.send_command_timing(cmd)
        match = re.search(r'([0-9a-f]{32})', output.lower())
        if match:
            deviceMD5 = match.group(1)
            print(f"{prefix} Device MD5:   {deviceMD5}")
            print(f"{prefix} Expected MD5: {expectedMD5.lower()}")
            if deviceMD5 == expectedMD5.lower():
                print(f"{prefix} MD5 verification passed")
                return True
            else:
                print(f"{prefix} MD5 verification FAILED")
                return False
        else:
            print(f"{prefix} Could not read MD5 from output")
            return False
        
    except Exception as e:
        print(f'{prefix} Exception during MD5 verification: {e}')
        return False    

def DistributeImageToDevice(dev, imageName, imagePath, expectedMD5, tftpServerIP):
    
    prefix = f"[{dev['hostname']} | {dev['ip']}]"

    print(f"{prefix} Connecting to device {dev['hostname']} {dev['ip']}...")
    ssh_params = {**defaultSSHParams, 'host': dev['ip']}

    try:
        ssh = ConnectHandler(**ssh_params)

        if ImageExistsOnFlash(ssh, imageName, prefix):
            VerifyImageMD5(ssh, imageName, expectedMD5, prefix)
        else:
            if CanCopyFile(ssh, imagePath, prefix):
                if SendImageTFTP(ssh, imageName, tftpServerIP, prefix):
                    VerifyImageMD5(ssh, imageName, expectedMD5, prefix)
            else:
                print(f'{prefix} Image send error, not enough space or other problem')

        ssh.disconnect()

    except Exception as e:
        print(f"{prefix} Cannot connect or upgrade device {dev['hostname']} {dev['ip']}: {e}")




# ===============
# SCRIPT WORKFLOW
# ===============


def main():
    devices = GetDevicesList('devices.csv')

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = []


        # Submit a task for each device to the ThreadPoolExecutor
        # executor.submit() schedules the function to run in a separate thread
        # and returns a Future object which we store in the 'futures' list

        for dev in devices:
            futures.append(
                executor.submit(
                    DistributeImageToDevice,
                    dev,
                    imageName,
                    imagePath,
                    expectedMD5,
                    tftpServerIP
                )
            )

        # Wait for all tasks to finish; raises exceptions if any task failed
        for future in as_completed(futures):
            future.result()

if __name__ == "__main__":
    main()