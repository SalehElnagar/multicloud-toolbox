// gcloud-crc32c implements the Google Cloud CLI checksum subprocess interface.
package main

import (
	"encoding/base64"
	"encoding/binary"
	"flag"
	"fmt"
	"hash/crc32"
	"io"
	"log"
	"os"
	"strings"
)

func main() {
	os.Exit(run())
}

func run() int {
	var suppliedData *string
	flag.Func("d", "optional data chunk to hash. If not set, a file path must be provided.", func(data string) error {
		suppliedData = &data
		return nil
	})
	encode := flag.Bool("e", false, "encode hash as Base64 in big-endian byte order")
	length := flag.Int64("l", 0, "optional length in bytes to hash")
	offset := flag.Int64("o", 0, "optional starting byte")
	flag.Usage = func() {
		fmt.Printf("Usage: %s [-l LENGTH] [-o OFFSET] [-e] (-d DATA | FILE_PATH)\n", os.Args[0])
		flag.PrintDefaults()
	}
	flag.Parse()

	input, closeInput, openErr := openInput(suppliedData, *offset, *length)
	if openErr != nil {
		log.Print(openErr)
		return 1
	}
	defer closeInput()

	checksum, hashErr := hashRange(input, *offset, *length)
	if hashErr != nil {
		log.Print(hashErr)
		return 1
	}
	printChecksum(checksum, *encode)
	return 0
}

func openInput(data *string, offset, length int64) (io.ReadSeeker, func(), error) {
	// An explicit empty -d selects an empty stream.
	if data != nil && flag.NArg() == 0 {
		return strings.NewReader(*data), func() {}, nil
	}
	if data != nil || flag.NArg() != 1 {
		flag.Usage()
		return nil, nil, fmt.Errorf("Invalid arguments")
	}
	if flag.Arg(0) == "-" {
		if offset != 0 || length != 0 {
			flag.Usage()
			return nil, nil, fmt.Errorf("Offset and length flags are not supported when reading from stdin")
		}
		return os.Stdin, func() {}, nil
	}

	inputFile, err := os.Open(flag.Arg(0))
	if err != nil {
		return nil, nil, fmt.Errorf("Open failed: %w", err)
	}
	return inputFile, func() { inputFile.Close() }, nil
}

func hashRange(input io.ReadSeeker, offset, length int64) (uint32, error) {
	if offset > 0 {
		if _, err := input.Seek(offset, io.SeekStart); err != nil {
			return 0, fmt.Errorf("Seek failed: %w", err)
		}
	}
	var source io.Reader = input
	if length > 0 {
		source = io.LimitReader(input, length)
	}
	checksum := crc32.New(crc32.MakeTable(crc32.Castagnoli))
	if _, err := io.Copy(checksum, source); err != nil {
		return 0, fmt.Errorf("Hashing failed: %w", err)
	}
	return checksum.Sum32(), nil
}

func printChecksum(checksum uint32, encode bool) {
	if encode {
		var digest [4]byte
		binary.BigEndian.PutUint32(digest[:], checksum)
		fmt.Println(base64.StdEncoding.EncodeToString(digest[:]))
		return
	}
	fmt.Println(checksum)
}
