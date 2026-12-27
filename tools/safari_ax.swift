// Read the focused accessibility tree in an isolated FrameTrace Safari check.
// Only counts and a fixed whitelist of expected control names leave the process.
import AppKit
import ApplicationServices
import Foundation

guard CommandLine.arguments.count == 2, CommandLine.arguments[1].hasPrefix("FT-Safari-"), AXIsProcessTrusted(), let safari = NSRunningApplication.runningApplications(withBundleIdentifier:"com.apple.Safari").first else {exit(2)}
let root = AXUIElementCreateApplication(safari.processIdentifier)
func get(_ el: AXUIElement, _ key: String) -> CFTypeRef? {
    var item: CFTypeRef?
    guard AXUIElementCopyAttributeValue(el,key as CFString,&item) == .success else { return nil }
    return item
}
guard let win = get(root,"AXFocusedWindow") else {exit(3)}
let window = win as! AXUIElement
let title = get(window, "AXTitle") as? String ?? ""
guard title.contains(CommandLine.arguments[1]) else {exit(4)}
let wanted = ["制作面板布局","调整面板","制作工作区","项目与工作区","靠右停放","靠左停放","浮动面板","移至独立窗口","恢复默认位置","项目台","专业工坊","工业工程","搜索制作工具","键盘快捷键"]
var roles = [String:Int](), names = Set<String>(), focused = Set<String>(), count=0
func walk(_ element:AXUIElement, _ inside:Bool, _ depth:Int){
    if count>3500 || depth>48 {return}
    count += 1
    let role = get(element,"AXRole") as? String ?? ""
    let included = inside || role == "AXWebArea"
    if included {
        roles[role,default:0] += 1
        for attribute in ["AXDescription","AXTitle","AXHelp"]{
            if let text = get(element,attribute) as? String {
                for w in wanted where text.contains(w) {
                    names.insert(w)
                    if get(element,"AXFocused") as? Bool == true {focused.insert(w)}
                }
            }
        }
    }
    if let children = get(element,"AXChildren") as? [AXUIElement]{
        for child in children {walk(child,included,depth+1)}
    }
}
walk(window,false,0)
let result: [String:Any] = ["roles":roles, "names":names.sorted(), "focus":focused.sorted(),"type":"macOS Accessibility API • Safari"]
let data = try JSONSerialization.data(withJSONObject:result, options:[.sortedKeys])
FileHandle.standardOutput.write(data)
