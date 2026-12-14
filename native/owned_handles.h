#pragma once
#include <memory>
#include <mutex>
#include <unordered_map>
#include <cstdint>
#include <atomic>
inline std::atomic<std::uintptr_t> owned_serial{0};
// Monotonic tokens cannot become a pointer into a later allocation after close.
// An operation holds a lease until its stream has completed; close rejects new
// operations and releases resources after the last active lease ends.
template<class T> class OwnedHandles {
 std::mutex lock;std::unordered_map<std::uintptr_t,std::shared_ptr<T>>objects;
 public:
 void* add(std::shared_ptr<T> value){std::lock_guard<std::mutex>guard(lock);auto id=++owned_serial;objects.emplace(id,std::move(value));return reinterpret_cast<void*>(id);}
 std::shared_ptr<T> get(void*token){std::lock_guard<std::mutex>guard(lock);auto i=objects.find(reinterpret_cast<std::uintptr_t>(token));return i==objects.end()?nullptr:i->second;}
 void close(void*token){std::shared_ptr<T>lease;{std::lock_guard<std::mutex>guard(lock);auto i=objects.find(reinterpret_cast<std::uintptr_t>(token));if(i!=objects.end()){lease=std::move(i->second);objects.erase(i);}}}
};
