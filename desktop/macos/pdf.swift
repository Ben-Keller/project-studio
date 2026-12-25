import Foundation
import PDFKit

let input = FileHandle.standardInput.readDataToEndOfFile()
guard input.count <= 12 * 1024 * 1024, let pdf = PDFDocument(data: input),
      !pdf.isLocked, pdf.pageCount <= 200 else { exit(1) }
var remaining = 2_000_000
for i in 0..<pdf.pageCount {
    autoreleasepool {
        let text = pdf.page(at: i)?.string ?? ""
        remaining -= text.utf8.count + 1
        if remaining < 0 { exit(1) }
        print(text)
    }
}
