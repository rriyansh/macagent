#if os(macOS)
import Foundation
import Security

struct ProviderCredentials {
    enum Failure: Error { case invalidKey, keychainUnavailable }

    enum Provider: String { case openai, gemini }

    private static func identity(_ provider: Provider) -> [String: Any] {
        [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "dev.macagent.provider",
        kSecAttrAccount as String: provider.rawValue,
        kSecAttrSynchronizable as String: false,
        ]
    }

    static func saveOpenAIKey(_ key: String) throws { try saveKey(key, for: .openai) }

    static func saveKey(_ key: String, for provider: Provider) throws {
        let bytes = Array(key.utf8)
        guard (8...256).contains(bytes.count), bytes.allSatisfy({
            (48...57).contains($0) || (65...90).contains($0) ||
            (97...122).contains($0) || $0 == 45 || $0 == 95
        }) else { throw Failure.invalidKey }

        var item = identity(provider)
        item[kSecValueData as String] = Data(bytes)
        let added = SecItemAdd(item as CFDictionary, nil)
        if added == errSecSuccess { return }
        if added == errSecDuplicateItem {
            let attributes = [kSecValueData as String: Data(bytes)]
            if SecItemUpdate(identity(provider) as CFDictionary, attributes as CFDictionary) == errSecSuccess { return }
        }
        throw Failure.keychainUnavailable
    }

    static func forgetOpenAIKey() throws { try forgetKey(for: .openai) }

    static func forgetKey(for provider: Provider) throws {
        let removed = SecItemDelete(identity(provider) as CFDictionary)
        guard removed == errSecSuccess || removed == errSecItemNotFound else {
            throw Failure.keychainUnavailable
        }
    }
}
#endif
