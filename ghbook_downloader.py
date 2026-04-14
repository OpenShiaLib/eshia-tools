import requests
import os
from pathlib import Path
import re

def extract_base_info(url):
    """Extract base information from URL"""
    # Extract base file name (handles both -jX and -koli patterns)
    match = re.search(r'file=(\d+-[a-z]+-[^-]+)', url)
    if match:
        base_name = match.group(1)
        return base_name
    return None

def extract_id_pattern(url):
    """Extract ID pattern from URL"""
    match = re.search(r'id=(\d+)', url)
    if match:
        return match.group(1)
    return None

def create_download_url(base_url, volume_number, base_id):
    """Create download URL for specific volume number"""
    # Replace volume pattern in file parameter
    new_url = re.sub(r'(-koli|-j\d+)(\.epub)', f'-j{volume_number}\\2', base_url)
    
    # Update ID if it follows the pattern with volume number embedded
    if len(base_id) > 4:  # Pattern like 1002628001
        # Extract base ID (middle part) and create new ID
        middle_id = base_id[2:-3] if len(base_id) > 7 else base_id
        new_id = f"10{middle_id}{volume_number:03d}"
        new_url = re.sub(r'id=\d+', f'id={new_id}', new_url)
    
    return new_url

def download_file(url, save_path):
    """Download file from URL"""
    try:
        print(f"Downloading: {url}")
        response = requests.get(url, stream=True, timeout=30)
        
        if response.status_code == 200:
            with open(save_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
            
            file_size = os.path.getsize(save_path) / (1024 * 1024)  # MB
            print(f"✓ Download successful: {save_path.name} ({file_size:.2f} MB)")
            return True
        else:
            print(f"✗ Error: Status code {response.status_code}")
            return False
    except Exception as e:
        print(f"✗ Download error: {str(e)}")
        return False

def main():
    """Main function to run the interactive download script"""
    print("=" * 60)
    print("Book Volume Downloader from ghbook.ir")
    print("=" * 60)
    
    # Get base URL
    base_url = input("\nEnter sample link:\n").strip()
    
    # Extract base name and ID
    base_name = extract_base_info(base_url)
    base_id = extract_id_pattern(base_url)
    
    if not base_name:
        print("Error: Cannot extract file name from URL")
        return
    
    if not base_id:
        print("Error: Cannot extract ID from URL")
        return
    
    print(f"\nBase file name: {base_name}")
    print(f"Base ID: {base_id}")
    
    # Get volume range
    try:
        start_volume = int(input("\nStart volume number: ").strip())
        end_volume = int(input("End volume number: ").strip())
        
        if start_volume > end_volume:
            print("Error: Start volume must be less than or equal to end volume")
            return
    except ValueError:
        print("Error: Please enter valid integers")
        return
    
    # Create save folder
    folder_name = base_name
    save_folder = Path(folder_name)
    save_folder.mkdir(exist_ok=True)
    print(f"\nSave folder: {save_folder.absolute()}")
    
    # Start downloading
    print(f"\nStarting download of volumes {start_volume} to {end_volume}...")
    print("-" * 60)
    
    successful_downloads = 0
    failed_downloads = []
    
    for volume in range(start_volume, end_volume + 1):
        download_url = create_download_url(base_url, volume, base_id)
        
        # Output file name
        file_name = f"{base_name}-j{volume}.epub"
        save_path = save_folder / file_name
        
        # Check if file exists
        if save_path.exists():
            print(f"⊙ Volume {volume} already downloaded, skipping: {file_name}")
            successful_downloads += 1
            continue
        
        # Download file
        if download_file(download_url, save_path):
            successful_downloads += 1
        else:
            failed_downloads.append(volume)
        
        print()
    
    # Summary
    print("=" * 60)
    print("Download Summary:")
    print(f"  Successful: {successful_downloads} volumes")
    print(f"  Failed: {len(failed_downloads)} volumes")
    if failed_downloads:
        print(f"  Failed volumes: {', '.join(map(str, failed_downloads))}")
    print("=" * 60)

if __name__ == "__main__":
    main()

